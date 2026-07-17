import import_declare_test
import os
import os.path as op
from datetime import datetime, timedelta
import glob
import traceback

import ta_util2.configure as conf
import ta_util2.file_monitor as file_monitor
import ta_util2.state_store as ss
import ta_util2.utils as utils
import ta_util2.log as log
import mysql_common as mc
import mysql_consts as c


_LOGGER = log.Logs().get_logger(c.mysql_log)


class MySQLConfig(conf.TAConfig):
    """
    Handles box related config, password encryption/decryption
    """

    host_user_passwds = ((c.hostname, c.username, c.password),)

    def __init__(self):
        super(MySQLConfig, self).__init__()
        self.default_configs = None

    def get_configs(self):
        super(MySQLConfig, self).get_configs()
        default_configs = self._get_default_configs()
        account = default_configs[c.mysql_data_collection_settings]
        if all(account[k] for k in self.host_user_passwds[0]):
            self.encrypt_credentials(account, c.mysql_conf,
                                     c.mysql_data_collection_settings,
                                     self.host_user_passwds)
            self.decrypt_credentials(account, self.host_user_passwds)
            self._update_stanza_configs(default_configs)
        dbx_data = default_configs[c.mysql_dbx_settings]
        self.decrypt_dbx_credentials(dbx_data, c.mysql_db_creds)
        self.default_configs = default_configs
        return self.meta_configs, self.stanza_configs, default_configs

    def _get_default_configs(self):
        """
        Get default configuration of this TA
        If default/mysql_db.conf doesn't contain the
        default config assign the default configuration
        """

        conf.reload_confs((c.mysql_conf,), self.meta_configs[c.session_key],
                          self.meta_configs[c.server_uri])
        conf_mgr = conf.ConfManager(self.meta_configs[c.server_uri],
                                    self.meta_configs[c.session_key])
        configs = conf_mgr.get_conf("-", "-", c.mysql_conf)
        dict_configs = {config["stanza"]: config for config in configs}
        dict_configs[c.meta] = self.meta_configs
        return dict_configs

    @staticmethod
    def _is_credential_section(section, option):
        encrypted = {
            c.mysql_data_collection_settings: (c.username, c.password)
        }
        if section in encrypted and option in encrypted[section]:
            return True
        return False

    def _update_stanza_configs(self, defaults):
        if not self.stanza_configs:
            return

        mysql_vars = mc.get_mysql_variables(
            defaults[c.mysql_data_collection_settings])
        if not mysql_vars:
            raise Exception("Failed to get global variables from MySQL db")

        default_start_date = datetime.today() - timedelta(days=7)
        default_start_date = datetime.strftime(
            default_start_date, "%Y-%m-%d %H:%M:%S")
        start_date = defaults[c.mysql_data_collection_settings][c.start_date]
        if not start_date:
            start_date = default_start_date
        else:
            try:
                datetime.strptime(start_date, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                _LOGGER.error("Invalid bin log start datetime=%s, expect %s "
                              "format. Use default start datetime which is 7 "
                              "days ago", "%Y-%m-%d %H:%M:%S", start_date)
                start_date = default_start_date

        valid_log_types = {
            c.bin_log: 120,
            c.util_log: 60,
            c.slow_query_log: 60,
        }

        for stanza in self.stanza_configs:
            log_type = stanza.get(c.log_type)
            if log_type not in valid_log_types:
                _LOGGER.warn("Unknown log_type=%s, ignore it", log_type)
                continue

            try:
                duration = int(stanza.get(c.duration))
            except ValueError:
                duration = valid_log_types[log_type]
                _LOGGER.warn("Invalid duration=%s for stanza=%s. "
                             "Use default=%s", stanza.get(c.duration),
                             stanza[c.name], duration)

            stanza[c.start_date] = start_date
            stanza[c.duration] = duration
            stanza.update(self.meta_configs)
            stanza.update(defaults[c.mysql_global_settings])
            stanza.update(defaults[c.mysql_dbx_settings])
            stanza.update(defaults[c.mysql_data_collection_settings])
            if not stanza[c.index]:
                stanza[c.index] = "main"

            if not stanza[c.hostname]:
                stanza[c.hostname] = "127.0.0.1"

            if not stanza[c.port]:
                stanza[c.port] = "3306"

            stanza[c.mysql_opts] = mysql_vars
        return self.stanza_configs


class MySQLConfMonitor(file_monitor.FileMonitor):
    def __init__(self, callback):
        super(MySQLConfMonitor, self).__init__(callback)

    def files(self):
        app_dir = op.dirname(op.dirname(op.abspath(__file__)))
        return (
            op.join(app_dir, "local", c.mysql_conf_file),
            op.join(app_dir, "bin", "ta_util2", "setting.conf")
        )


def clear_checkpoints(meta, default_settings):
    collect_settings = default_settings[c.mysql_data_collection_settings]
    collect_settings = {
        c.start_date: collect_settings[c.start_date],
    }
    appname = utils.get_appname_from_path(op.abspath(__file__))
    store = ss.StateStore(meta, appname)
    ckpt_settings = store.get_state(c.mysql_data_collection_settings)
    if not ckpt_settings:
        store.update_state(c.mysql_data_collection_settings, collect_settings)
        return

    if ckpt_settings[c.start_date] == collect_settings[c.start_date]:
        return

    _LOGGER.warn("Data collection start date for bin log has been changed. "
                 "Remove previous binlog checkpoints.")

    for f in glob.glob(op.join(meta[c.checkpoint_dir], "*.binlog")):
        try:
            os.remove(f)
        except Exception:
            _LOGGER.error("Failed to remove checkpoint file %s, error=%s",
                          f, traceback.format_exc())
    store.update_state(c.mysql_data_collection_settings, collect_settings)
