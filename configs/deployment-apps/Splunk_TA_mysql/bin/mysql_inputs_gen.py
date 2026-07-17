from __future__ import print_function
import import_declare_test
from future import standard_library
standard_library.install_aliases()
import os
import os.path as op
import re
import argparse
import traceback
import configparser
import io
import itertools
import urllib.parse

import ta_util2.log as log
import ta_util2.utils as utils
import ta_util2.configure as conf
import mysql_common
import mysql_consts as c


_LOGGER = log.Logs().get_logger(c.mysql_log)


def _get_log_files(config, mysql_vars, log_files, sourcetypes):
    res = []
    for f, sourcetype in zip(log_files, sourcetypes):
        f = f.strip()
        sourcetype = sourcetype.strip()
        if f not in mysql_vars:
            if op.sep in f:
                log_file = f
            else:
                msg = ("{} is not in mysql global variables and it is not a "
                       "file path. Will ignore this file monitor").format(f)
                _LOGGER.warn(msg)
                if config.get(c.interactive):
                    print(msg)
                continue
        else:
            log_file = mysql_vars[f]
            if os.name == 'nt':
                pat = re.compile(r"([\w\-\.])*$")
                log_file_match = re.search(pat, log_file)
                log_file = log_file_match.group(0)
            
            if op.sep not in log_file:
                datadir = mysql_vars.get("datadir", "")
                log_file = op.join(datadir, log_file)

        if os.name == "nt":
            log_file = log_file.replace("\\\\", "\\")

        res.append((log_file + "*", sourcetype))

    return res


def generate_mysql_inputs_stanzas_rest(config, mysql_vars):
    """
    @config: dict like object which contains:
    {
        username: username,
        password: password,
        index: main,
        logfiles: log1,log2,...,
        server_uri:,
        session_key:,
    }
    @mysql_vars: key/value dict
    """

    # datadir, general_log, log_slow_admin_statements, log_output,
    # performance_schema, relay_log_info_file, slow_query_log, sql_log_bin,
    conf_mgr = conf.ConfManager(config[c.server_uri], config[c.session_key])
    log_files = config["log_files"].split(",")
    sourcetypes = config["sourcetypes"].split(",")
    res = _get_log_files(config, mysql_vars, log_files, sourcetypes)

    # https://server_uri/servicesNS/<user>/<app>/data/inputs/monitor/<stanza>
    appname = utils.get_appname_from_path(op.abspath(__file__))
    uri_temp = "{}/servicesNS/nobody/{}/data/inputs/monitor/{}"
    uri_temp2 = "{}/servicesNS/nobody/{}/data/inputs/monitor"
    msg_temp = "Failed to {} file monitor data input for {}"
    for log_file, sourcetype in res:
        stanza_name = urllib.parse.quote_plus(log_file)
        msg = msg_temp.format("delete", log_file)
        uri = uri_temp.format(config[c.server_uri], appname, stanza_name)
        res = conf_mgr._do_request(uri, "DELETE", None, msg)

        payload = {
            "disabled": "false",
            "followTail": "false",
            "sourcetype": "mysql:{}".format(sourcetype),
            "index": config[c.index],
            "name": log_file,
        }
        uri = uri_temp2.format(config[c.server_uri], appname)
        msg = msg_temp.format("create", log_file)
        conf_mgr._do_request(uri, "POST", payload, msg)


def generate_mysql_inputs_stanzas(config, mysql_vars):
    """
    @config: dict like object which contains:
    {
        username: username,
        password: password,
        index: main,
        logfiles: log1,log2,...
    }
    @mysql_vars: key/value dict
    """

    # datadir, general_log, log_slow_admin_statements, log_output,
    # performance_schema, relay_log_info_file, slow_query_log, sql_log_bin,
    log_files = config["log_files"].split(",")
    sourcetypes = config["sourcetypes"].split(",")

    stanza = ("[monitor://{1}]{0}"
              "crcSalt = <SOURCE>{0}"
              "disabled = false{0}"
              "followTail = false{0}"
              "sourcetype = mysql:{2}{0}"
              "index = {3}{0}{0}")
    stanzas = []
    res = _get_log_files(config, mysql_vars, log_files, sourcetypes)
    for log_file, sourcetype in res:
        content = stanza.format("\n", log_file,
                                sourcetype, config[c.index])
        stanzas.append(content)
    return stanzas


def _get_settings_from_file(d, section=None):
    file_dir = op.join(op.dirname(op.dirname(op.abspath(__file__))), d)
    mysql_conf = op.join(file_dir, c.mysql_conf_file)
    settings = {}
    if not op.exists(mysql_conf):
        return settings

    parser = configparser.ConfigParser()
    parser.optionxform = str
    with io.open(mysql_conf, "r", encoding="utf_8_sig") as fp:
        parser.readfp(fp)

    if section:
        if section in parser.sections():
            for option in parser.options(section):
                settings[option] = parser.get(section, option)
    else:
        for section in parser.sections():
            settings[section] = {}
            for option in parser.options(section):
                settings[section][option] = parser.get(section, option)
    return settings


def _commit_configs(config):
    g_section = c.mysql_global_settings
    d_section = c.mysql_data_collection_settings
    local_settings = _get_settings_from_file("local")

    new_parser = configparser.ConfigParser()
    new_parser.optionxform = str
    for section, options in list(local_settings.items()):
        new_parser.add_section(section)
        for k, v in list(options.items()):
            new_parser.set(section, k, v)

    for s in (d_section, g_section):
        if s not in new_parser.sections():
            new_parser.add_section(s)

    new_parser.set(g_section, c.index, config[c.index])
    new_parser.set(g_section, c.username, config[c.username])
    new_parser.set(g_section, c.password, config[c.password])
    new_parser.set(d_section, c.mysql_file_monitor_enabled, "1")

    file_dir = op.join(op.dirname(op.dirname(op.abspath(__file__))), "local")
    if not op.exists(file_dir):
        os.mkdir(file_dir)

    mysql_conf = op.join(file_dir, c.mysql_conf_file)
    with open(mysql_conf, "w") as fp:
        new_parser.write(fp)


def _get_configs():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", dest=c.username, type=str,
                        action="store", required=True,
                        help="Username of the database")
    parser.add_argument("--password", dest=c.password, type=str,
                        action="store", required=True,
                        help="Password of the database")
    parser.add_argument("--index", dest=c.index, type=str,
                        action="store", required=False,
                        default="main",
                        help="Splunk index to hold the data. Default is main")

    opts = parser.parse_args()
    g_settings = _get_settings_from_file("default", section=c.mysql_log_files)
    l_settings = _get_settings_from_file("local", section=c.mysql_log_files)
    g_settings.update(l_settings)
    d_settings = {
        c.username: opts.username,
        c.password: opts.password,
        c.index: opts.index,
    }

    d_settings[c.interactive] = True
    d_settings.update(g_settings)
    return d_settings


def _get_non_monitor_stanzas():
    local_dir = op.join(op.dirname(op.dirname(op.abspath(__file__))), "local")
    input_conf = op.join(local_dir, "inputs.conf")
    if not op.exists(input_conf):
        return ""

    stanzas = {}
    with io.open(input_conf, "r", encoding="utf_8_sig") as fp:
        parser = configparser.ConfigParser()
        parser.optionxform = str
        parser.readfp(fp)
        for section in parser.sections():
            if section.startswith("monitor://"):
                continue

            kvs = []
            for o in parser.options(section):
                kvs.append(
                    "{} = {}".format(o, parser.get(section, o)))
            stanzas[section] = os.linesep.join(kvs)

    res = "".join(("[{1}]{0}{2}{0}{0}".format(os.linesep, k, v, os.linesep)
                   for k, v in list(stanzas.items())))
    return res


def _do_generate_mysql_inputs(config):
    """
    @config: dict like object which contains:
    {
        username: username,
        password: password,
        index: main,
        log_files: log1,log2,...
        sourcetypes: sourcetype1,sourcetype2,...
        interactive: True,
    }
    """

    mysql_variables = mysql_common.get_mysql_variables(config)
    if not mysql_variables:
        msg = "Failed to get mysql global variables."
        _LOGGER.error(msg)
        if config.get(c.interactive):
            print(msg)
        raise Exception(msg)

    if config.get(c.interactive):
        stanzas = generate_mysql_inputs_stanzas(config, mysql_variables)
        non_monitor_stanzas = _get_non_monitor_stanzas()

        local_dir = op.join(op.dirname(op.dirname(op.abspath(__file__))),
                            "local")
        if not op.exists(local_dir):
            os.mkdir(local_dir)

        input_conf = op.join(local_dir, "inputs.conf")
        with open(input_conf, "w") as f:
            f.write(non_monitor_stanzas)
            f.write("".join(stanzas))
    else:
        generate_mysql_inputs_stanzas_rest(config, mysql_variables)


def generate_mysql_inputs(config):
    try:
        _do_generate_mysql_inputs(config)
    except Exception:
        msg = "Failed to generate inputs.conf, error={}".format(
            traceback.format_exc())
        _LOGGER.error(msg)
        raise


def main():
    config = _get_configs()
    generate_mysql_inputs(config)
    _commit_configs(config)
    print ("Finished generating inputs.conf under local directory, "
           "please very the file monitor data inputs in it and reboot "
           "Splunkd to make it effective.")


if __name__ == "__main__":
    main()
