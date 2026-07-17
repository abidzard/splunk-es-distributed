from __future__ import print_function
import import_declare_test
from future import standard_library
standard_library.install_aliases()
import sys
import os.path as op
import queue
import time
import traceback

import ta_util2.log as log
import ta_util2.utils as utils
import mysql_consts as c

_LOGGER = log.Logs().get_logger(c.mysql_log)

import ta_util2.job_scheduler as sched
import ta_util2.job_source as js
import ta_util2.data_loader as dl
import ta_util2.event_writer as event_writer
import ta_util2.configure as conf
import mysql_inputs_gen as gen
import mysql_dbx_inputs_gen as dbx_gen
import mysql_job_factory as jf
import mysql_config as mc


def generate_dbx_inputs(mysql_config):
    d_settings = mysql_config[c.mysql_dbx_settings]
    dbx_enabled = d_settings[c.mysql_dbx_enabled]
    db_creds = d_settings[c.mysql_db_creds]
    if utils.is_false(dbx_enabled) or not db_creds:
        return

    # username|password|db|host[:port],host[:port],...; or
    # username|password|host[:port],host[:port],...;
    host_creds = {}
    db_creds = db_creds.split(c.rec_sep)
    for db_cred in db_creds:
        rec = db_cred.split(c.cred_sep)
        if len(rec) not in (3, 4):
            continue

        hosts = rec[-1].split(c.host_sep)
        for host in hosts:
            userpassdb = [r.strip() for r in rec[:-1]]
            if len(userpassdb) == 2:
                # No db, use mysql by default
                userpassdb.append("mysql")

            host_creds[host] = userpassdb

    appname = utils.get_appname_from_path(op.abspath(__file__))
    index = mysql_config[c.mysql_global_settings][c.index]
    dbx = dbx_gen.DbxInputsGenerator(mysql_config[c.meta][c.server_uri],
                                       mysql_config[c.meta][c.session_key],
                                       "mysql", index, "mysql_dbx")
    _LOGGER.info("Start generating DBX data inputs.")
    try:
        dbx.generate_dbx_inputs("nobody", appname, host_creds)
    except Exception:
        _LOGGER.error("Failed to generate DBX data inputs, error=%s",
                      traceback.format_exc())
    finally:
        conf_mgr = conf.ConfManager(mysql_config[c.meta][c.server_uri],
                                    mysql_config[c.meta][c.session_key])
        conf_mgr.update_conf_properties(
            "nobody", appname, c.mysql_conf, c.mysql_dbx_settings,
            {c.mysql_db_creds: "", c.mysql_dbx_enabled: 0})
    _LOGGER.info("End of generating DBX data inputs.")


def generate_mysql_inputs(mysql_config):
    fm_stanza = mysql_config[c.mysql_data_collection_settings]
    if utils.is_false(fm_stanza[c.mysql_file_monitor_enabled]):
        return

    fm_stanza.update(mysql_config[c.meta])
    fm_stanza.update(mysql_config[c.mysql_global_settings])
    fm_stanza.update(mysql_config[c.mysql_log_files])

    _LOGGER.info("Start generating inputs.conf.")
    try:
        gen.generate_mysql_inputs(fm_stanza)

        appname = utils.get_appname_from_path(op.abspath(__file__))
        conf_mgr = conf.ConfManager(mysql_config[c.meta][c.server_uri],
                                    mysql_config[c.meta][c.session_key])
        res = conf_mgr.update_conf_properties(
            "nobody", appname, c.mysql_conf, c.mysql_data_collection_settings,
            {c.mysql_file_monitor_enabled: 0})

        if not res:
            _LOGGER.error("Failed to update file monitor inputs generation to 0 "
                          "after generating the inputs.conf.")
        _LOGGER.info("End of generating inputs.conf.")
    except Exception:
        _LOGGER.error("Can not generate file monitor stanzas in inputs.conf.")


def _setup_signal_handler(data_loader):
    """
    Setup signal handlers
    @data_loader: data_loader.DataLoader instance
    """

    def _handle_exit(signum, frame):
        _LOGGER.info("MySQL TA is going to exit...")
        data_loader.tear_down()

    utils.handle_tear_down_signals(_handle_exit)


def _get_file_change_handler(data_loader, meta_configs):
    def reload_and_exit(changed_files):
        _LOGGER.info("Reload conf %s", changed_files)
        conf.reload_confs(changed_files, meta_configs[c.session_key],
                          meta_configs[c.server_uri])
        data_loader.tear_down()

    return reload_and_exit


class ModinputJobSource(js.JobSource):

    def __init__(self, stanza_configs):
        self._done = False
        self._job_q = queue.Queue()
        self.put_jobs(stanza_configs)

    def put_jobs(self, jobs):
        for job in jobs:
            self._job_q.put(job)

    def get_jobs(self, timeout=0):
        jobs = []
        try:
            while 1:
                jobs.append(self._job_q.get(timeout=timeout))
        except queue.Empty:
            return jobs


def collect_mysql_log(meta, tasks):
    writer = event_writer.EventWriter()
    job_src = ModinputJobSource(tasks)
    job_factory = jf.MySQLJobFactory(job_src, writer)
    job_scheduler = sched.JobScheduler(job_factory)
    data_loader = dl.GlobalDataLoader.get_data_loader(
        tasks, job_scheduler, writer)
    callback = _get_file_change_handler(data_loader, meta)
    conf_monitor = mc.MySQLConfMonitor(callback)
    data_loader.add_timer(conf_monitor.check_changes, time.time(), 60)

    _setup_signal_handler(data_loader)
    data_loader.run()


def run():
    mysql_conf = mc.MySQLConfig()
    meta, stanzas, global_settings = mysql_conf.get_configs()
    collect_settings = global_settings[c.mysql_data_collection_settings]
    log_level = global_settings[c.mysql_global_settings].get(
        c.log_level, "INFO")
    log.Logs().set_level(log_level)
    generate_mysql_inputs(global_settings)
    generate_dbx_inputs(global_settings)

    enabled = collect_settings[c.mysql_local_data_collection_enabled]
    if not stanzas or utils.is_false(enabled):
        return

    mc.clear_checkpoints(meta, global_settings)
    collect_mysql_log(meta, stanzas)


def do_scheme():
    """
    Feed splunkd the TA's scheme
    """

    print("""
    <scheme>
    <title>Splunk Add-on for MySQL Database</title>
    <description>Collects MySQL logs</description>
    <use_external_validation>true</use_external_validation>
    <streaming_mode>xml</streaming_mode>
    <use_single_instance>true</use_single_instance>
    <endpoint>
      <args>
        <arg name="name">
          <title>MySQL Data Input</title>
        </arg>
        <arg name="log_type">
          <title>MySQL Log Type</title>
        </arg>
        <arg name="duration">
          <title>Collection interval</title>
        </arg>
      </args>
    </endpoint>
    </scheme>
    """)


def usage():
    """
    Print usage of this binary
    """

    hlp = "%s --scheme|--validate-arguments|-h"
    print(hlp % sys.argv[0], file=sys.stderr)
    sys.exit(1)


def main():
    """
    Main entry point
    """

    args = sys.argv
    if len(args) > 1:
        if args[1] == "--scheme":
            do_scheme()
        elif args[1] == "--validate-arguments":
            sys.exit(0)
        elif args[1] in ("-h", "--h", "--help"):
            usage()
        else:
            usage()
    else:
        _LOGGER.info("Start MySQL TA")
        run()
        _LOGGER.info("Stop MySQL TA")
    sys.exit(0)


if __name__ == "__main__":
    main()
