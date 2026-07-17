"""
Create scheduling jobs
"""
import import_declare_test
import socket
import os.path as op
import traceback

import ta_util2.log as log
import ta_util2.state_store as ss
import ta_util2.job_factory as jf
import ta_util2.utils as utils
import mysql_consts as c


__all__ = ["MySQLJobFactory"]


_LOGGER = log.Logs().get_logger(c.mysql_log)


class MySQLCollectionJob(jf.Job):

    def __init__(self, job_id, config, collector):
        super(MySQLCollectionJob, self).__init__(job_id, config)
        self._config = config
        self._collector = collector

    def __call__(self):
        try:
            self._collector.collect_data()
        except Exception:
            _LOGGER.error("Failed to collect data for job=%s, reason=%s",
                          self.ident(), traceback.format_exc())

    def get(self, key, default=None):
        return self._config.get(key, default)


class MySQLJobFactory(jf.JobFactory):

    # Fix Cyclic import issue
    import mysql_data_loader as mdl

    def __init__(self, job_source, event_writer):
        super(MySQLJobFactory, self).__init__(job_source, event_writer)
        self._job_map = {
            c.bin_log: self.mdl.MySQLBinLogDataLoader,
            c.slow_query_log: self.mdl.MySQLSlowLogDataLoader,
            c.util_log: self.mdl.MySQLUtilDataLoader,
        }

    def _create_job(self, job):
        appname = utils.get_appname_from_path(op.abspath(__file__))
        job["host"] = job.get("host", socket.gethostname())
        job[c.index] = job.get(c.index, "main")
        job["appname"] = appname
        job[c.event_writer] = self._event_writer
        job[c.state_store] = ss.StateStore(
            job, appname, use_kv_store=job.get("use_kv_store"))

        assert job[c.log_type] in self._job_map
        Cls = self._job_map[job[c.log_type]]
        collector = Cls(job)
        return MySQLCollectionJob(job[c.log_type], job, collector)
