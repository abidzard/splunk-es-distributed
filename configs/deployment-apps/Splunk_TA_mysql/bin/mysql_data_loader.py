import import_declare_test
import os.path as op
import re
import threading
import collections
import socket
import string
import datetime
import time
import glob

from ta_util2.timed_popen import timed_popen
import ta_util2.log as log
import ta_util2.utils as utils
import mysql_consts as c

_LOGGER = log.Logs().get_logger(c.mysql_log)


def to_modinput_string(index, source, sourcetype, events):
    evt_fmt = ("<event><source>{0}</source><sourcetype>{1}</sourcetype>"
               "<index>{2}</index><time>{3}</time><data><![CDATA[{4}]]>"
               "</data></event>")
    events = (evt_fmt.format(source, sourcetype, index, e[0], e[1])
              for e in events)
    return "<stream>{}</stream>".format("".join(events))


class MySQLDataLoader(object):

    def __init__(self, config):
        self._config = config
        self._lock = threading.Lock()
        self._util = None

    def collect_data(self):
        if self._lock.locked():
            _LOGGER.info("Last time data collection is not done yet")
            return

        with self._lock:
            data = self._collect_data_with_lock()

        if data:
            self._index_data(data)

    def _collect_data_with_lock(self):
        pass

    def _index_data(self, data):
        pass

    def _execute_cli(self, cli):
        """
        @return: (output, error)
        """

        _LOGGER.info("Start %s", self._util)
        output = timed_popen(cli, self._config[c.duration] + 10)
        _LOGGER.info("End %s", self._util)

        if output[-1]:
            _LOGGER.error("%s timedout", self._util)
            return "", 1

        if not output[0] and output[1]:
            _LOGGER.warn("%s, warning=%s", self._util, output[1])
            return "", 1

        _LOGGER.debug("%s=%s", self._util, output[0])
        if not output[0]:
            return "", 0

        return output[0], 0


class MySQLBinLogDataLoader(MySQLDataLoader):

    def __init__(self, config):
        super(MySQLBinLogDataLoader, self).__init__(config)
        self._util = "mysqlbinlog"
        self._ckpts = {}
        d = datetime.datetime.utcnow() - datetime.datetime.today()
        self._timediff = int(d.total_seconds())
        _LOGGER.info("Timediff = %s", self._timediff)

        self._log_bin = self._config[c.mysql_opts].get("log_bin")

        base_name = self._config[c.mysql_opts].get("log_bin_basename")
        index_file = self._config[c.mysql_opts].get("log_bin_index")
        if base_name and op.sep in base_name:
            bin_log_dir = op.dirname(base_name)
        else:
            bin_log_dir = self._config[c.mysql_opts].get("datadir")
        self._bin_log_dir = bin_log_dir

        if index_file:
            index_files = [index_file]
        else:
            index_files = glob.glob(op.join(bin_log_dir, "*.index"))
        self._index_files = index_files
        self._time_fmt = "%Y-%m-%d %H:%M:%S"

    def _collect_data_with_lock(self):
        if self._log_bin != "ON" and not utils.is_true(self._log_bin):
            _LOGGER.info("bin log is not turned on")
            return

        binlogs = set()
        for index_file in self._index_files:
            with open(index_file) as f:
                for lin in f:
                    binlog = op.join(self._bin_log_dir,
                                     op.basename(lin.strip()))
                    binlogs.add(binlog)

        for binlog in binlogs:
            key = self._get_binlog_ckpt_file(binlog)
            self._ckpts[key] = self._get_ckpt(binlog)
            self._collect_data_from_binlog(binlog)

        return ""

    def _get_last_modified_time(self, fil):
        try:
            return op.getmtime(fil)
        except Exception:
            return None

    def binlog_changed(self, binlog):
        cur_mtime = self._get_last_modified_time(binlog)
        key = self._get_binlog_ckpt_file(binlog)
        last_mtime = self._ckpts[key][c.binlog_mtime]
        if cur_mtime is not None and cur_mtime != last_mtime:
            return True, cur_mtime
        return False, cur_mtime

    def _get_start_stop_date(self, binlog):
        key = self._get_binlog_ckpt_file(binlog)
        start_date_str = self._ckpts[key][c.stop_date]
        start_datetime = datetime.datetime.strptime(
            start_date_str, self._time_fmt)
        now = datetime.datetime.today()
        stop_date = start_datetime + datetime.timedelta(days=1)
        if now < stop_date:
            stop_date = now
        stop_date_str = stop_date.strftime(self._time_fmt)
        return start_date_str, stop_date_str

    def _collect_data_from_binlog(self, binlog):
        # mysqlbinlog --start-datetime="2005-12-25 11:25:56" binlog.000003
        start_date_str, stop_date_str = self._get_start_stop_date(binlog)
        start_date_opt = "--start-datetime={}".format(start_date_str)
        stop_date_opt = "--stop-datetime={}".format(stop_date_str)
        cli = [self._util, start_date_opt, stop_date_opt, binlog]
        _LOGGER.debug("Start %s", cli)
        output, error = self._execute_cli(cli)
        if not output and error:
            _LOGGER.error("Failed to process binlog=%s", binlog)
            return

        events = self._parse_data(output)
        if events:
            res = to_modinput_string(self._config.get(c.index, "main"),
                                     binlog, "mysql:binLog", events)
            self._config[c.event_writer].write_events(res)

        state = {c.stop_date: stop_date_str}

        self._write_ckpt(binlog, state)
        _LOGGER.debug("End of %s", cli)

    def _parse_data(self, output):
        state = "start"
        records = []
        record = []
        tran_pat = re.compile(r"^#\s*at\s*\d+$")
        datetime_pat = re.compile(r"^#(\d{6}\s+\d{1,2}:\d{1,2}:\d{1,2})")
        comment_pat = re.compile(r"^/\*!.*\*/;$")

        for lin in output.split("\n"):
            lin = lin.strip()
            if comment_pat.search(lin):
                continue

            if state == "tran_begin":
                m = tran_pat.search(lin)
                if not m:
                    record.append(lin)
                else:
                    records.append(record)
                    record = []
                    record.append(lin)
                    state = "meta_begin"
            elif state == "meta_begin":
                m = datetime_pat.search(lin)
                if m:
                    tran_datetime = m.group(1).split(" ")
                    tran_d = tran_datetime[0].strip()
                    tran_t = tran_datetime[-1].strip()
                    tran_datetime = " ".join((tran_d, tran_t))
                    try:
                        gmt_time = datetime.datetime.strptime(
                            tran_datetime, "%y%m%d %H:%M:%S")
                        gmt_time = utils.datetime_to_seconds(gmt_time)
                        tran_time = gmt_time + self._timediff
                    except ValueError:
                        tran_time = time.time()
                else:
                    tran_time = time.time()
                record.insert(0, tran_time)
                record.append(lin)
                state = "tran_begin"
            elif state == "start":
                m = tran_pat.search(lin)
                if m:
                    record.append(lin)
                    state = "meta_begin"

        for i, record in enumerate(records):
            records[i] = (record[0], "\n".join(record[1:]))
        return records

    def _get_binlog_ckpt_file(self, binlog):
        binlog = op.basename(binlog)
        return "{}.binlog".format(binlog)

    def _get_ckpt(self, binlog):
        key = self._get_binlog_ckpt_file(binlog)
        if key in self._ckpts:
            return self._ckpts[key]
        else:
            state = self._config[c.state_store].get_state(key)
            if not state:
                state = {
                    c.stop_date: self._config[c.start_date],
                    c.binlog_mtime: None,
                }
            return state

    def _write_ckpt(self, binlog, state):
        key = self._get_binlog_ckpt_file(binlog)
        state["version"] = "1"
        self._config[c.state_store].update_state(key, state)
        self._ckpts[key] = state


class MySQLSlowLogDataLoader(object):

    def __init__(self, config):
        pass

    def collect_data(self):
        pass


class MySQLUtilDataLoader(MySQLDataLoader):

    def __init__(self, config):
        """
        @config: dict like object which contains
        {
        log_type: xxx,
        server_uri: xxx,
        session_key: xxx,
        checkpoint_dir: xxx,
        duration: yyy,
        username: username,
        password: password,
        }
        """

        super(MySQLUtilDataLoader, self).__init__(config)

        self._util = "mysqldiskusage"
        port = config.get(c.port, "3306")
        if not port:
            port = "3306"

        host = config.get(c.hostname, "localhost")
        if not host:
            host = "localhost"

        connection = "--server={}:{}@{}:{}".format(
            config[c.username], config[c.password], host, port)
        self._cli = [self._util, connection, "--all", "--format=csv"]

    def _collect_data_with_lock(self):
        output, _ = self._execute_cli(self._cli)
        return output

    def _index_data(self, data):
        events = self._parse_data(data)
        res = to_modinput_string(self._config.get(c.index, "main"),
                                 self._util, "mysql:diskUsage", events)
        if res:
            self._config[c.event_writer].write_events(res)

    def _parse_data(self, data):
        state = "start"
        pat = re.compile(r"^(.+),(\d+)$")
        buf = collections.deque()
        records = []
        record = []
        for lin in data.split("\n"):
            lin = lin.strip()
            if not lin:
                continue

            if state == "start":
                m = pat.search(lin)
                if m:
                    assert len(buf) in (3, 4)
                    state = "records"
                    record.append("name={},size={}".format(
                        m.group(1), m.group(2)))
                else:
                    buf.append(lin)
            elif state == "records":
                m = pat.search(lin)
                if m:
                    record.append("name={},size={}".format(
                        m.group(1), m.group(2)))
                else:
                    log_type = self._get_log_type(buf)
                    for r in record:
                        rec = "{},{}".format(r, log_type)
                        records.append((time.time(), rec))
                    record = []
                    state = "start"

            if len(buf) > 4:
                buf.popleft()

        return records

    def _get_log_type(self, buf):
        cap_type = ""
        while buf:
            lin = buf.pop()
            if lin.startswith("#") and "permissions" not in lin:
                lin = lin[1:].lstrip().split()[:-1]
                cap_type = "".join([string.capitalize(w.strip()) for w in lin])
                break
        return "logtype={}".format(cap_type)


if __name__ == "__main__":
    import sys
    import mysql_common
    import ta_util2.state_store as ss

    log.Logs().get_logger(c.mysql_log)

    class Writer(object):
        def write_events(self, events):
            sys.stdout.write(events)

    meta = {
        c.server_uri: "https://localhost:8089",
        c.checkpoint_dir: ".",
    }
    config = {
        c.username: "hydra",
        c.password: "hydra",
        c.duration: 60,
        c.event_writer: Writer(),
        c.state_store: ss.StateStore(meta, "app"),
        c.start_date: "2015-01-01 00:00:00",
    }
    config[c.mysql_opts] = mysql_common.get_mysql_variables(config)

    util_dl = MySQLUtilDataLoader(config)
    util_dl.collect_data()

    bin_dl = MySQLBinLogDataLoader(config)
    bin_dl.collect_data()
