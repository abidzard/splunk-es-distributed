"""
Copyright (C) 2005 - 2010 Splunk Inc. All Rights Reserved.
Description:  This skeleton python script handles the parameters in the
configuration page.

    handleList method: lists configurable parameters in the configuration page
    corresponds to handleractions = list in restmap.conf

    handleEdit method: controls the parameters and saves the values
    corresponds to handleractions = edit in restmap.conf
"""

import import_declare_test
import time
import splunk.clilib.cli_common as scc
import splunk.admin as admin


import ta_util2.log as log
from ta_util2 import configure as conf
from ta_util2 import credentials as cred
from ta_util2 import utils
import mysql_consts as c

_LOGGER = log.Logs().get_logger("setup")


class ConfigApp(admin.MConfigHandler):
    valid_args = (c.index, c.log_level, c.mysql_local_data_collection_enabled,
                  c.hostname, c.port, c.username, c.password,
                  c.mysql_file_monitor_enabled, c.mysql_dbx_enabled,
                  c.mysql_db_creds, c.start_date)

    encrypted = conf.TAConfig.encrypted
    userpass_sep = conf.TAConfig.username_password_sep
    dummy = conf.TAConfig.dummy
    conf_file = c.mysql_conf

    def __init__(self, *args):
        self.mgr = cred.CredentialManager(self.getSessionKey(), scc.getMgmtUri())
        super(ConfigApp, self).__init__(*args)

    def setup(self):
        """
        Set up supported arguments
        """

        if self.requestedAction == admin.ACTION_EDIT:
            for arg in self.valid_args:
                self.supportedArgs.addOptArg(arg)

    def handleList(self, confInfo):
        """
        Read the initial values of the parameters from the custom file
        mysql_db.conf, and write them to the setup screen.

        If the app has never been set up, uses default/mysql_db.conf.

        If app has been set up, looks at local/mysql_db.conf first,
        then looks at default/mysql_db.conf only if there is no value for
        a field in local/mysql_db.conf

        For text fields, if the conf file says None, set to the empty string.
        """

        _LOGGER.info("start list")
        conf.reload_confs((self.conf_file,),
                          self.getSessionKey(), scc.getMgmtUri())

        confDict = self.readConf(self.conf_file)

        if confDict is not None:
            self._decryptCreds(confDict)
            for stanza, settings in list(confDict.items()):
                for key, val in list(settings.items()):
                    if key in self.valid_args and val is None:
                        val = ""

                    if key == c.password:
                        val = ""

                    confInfo[stanza].append(key, val)

        _LOGGER.info("end list")

    def handleEdit(self, confInfo):
        """
        After user clicks Save on setup screen, take updated parameters,
        normalize them, and save them somewhere
        """

        _LOGGER.info("start edit")
        args = self.callerArgs.data
        for arg in self.valid_args:
            if args.get(arg, None) and args[arg][0] is None:
                args[arg][0] = ""

        if c.index in args:
            self._handleUpdateGlobalSettings(confInfo, args)

        if c.mysql_file_monitor_enabled in args:
            self._handleUpdateDataCollectionSettings(confInfo, args)

        if c.mysql_dbx_enabled in args:
            self._handleUpdateDBXSettings(confInfo, args)

        conf.reload_confs((self.conf_file,),
                          self.getSessionKey(), scc.getMgmtUri())

        _LOGGER.info("end edit")

    def _getSettings(self, stanza, args, keys, confInfo):
        settings = {}
        for k in keys:
            if args.get(k):
                settings[k] = args[k][0]
                confInfo[stanza].append(k, args[k][0])
        return settings

    def _handleUpdateGlobalSettings(self, confInfo, args):
        keys = (c.index, c.log_level)
        stanza = c.mysql_global_settings
        settings = self._getSettings(stanza, args, keys, confInfo)

        if settings:
            self.writeConf(self.conf_file, stanza, settings)

    def _encryptCreds(self, settings):
        user, passwd = settings.get(c.username), settings.get(c.password)
        if (user and passwd and user != self.encrypted and
                passwd != self.encrypted):
            _LOGGER.info("encrypting")
            userpass = self.userpass_sep.join((user, passwd))
            self.mgr.update(settings[c.hostname], self.dummy,
                       userpass, self.appName)
            settings[c.username] = self.encrypted
            settings[c.password] = self.encrypted

    def _encryptDBXCreds(self, settings):
        dbx_cred = settings.get(c.mysql_db_creds)
        if (dbx_cred and dbx_cred != self.encrypted):
            _LOGGER.info("encrypting DBX inputs")
            self.mgr.update(c.mysql_db_creds, self.dummy,
                       dbx_cred, self.appName)
            settings[c.mysql_db_creds] = self.encrypted

    def _handleUpdateDataCollectionSettings(self, confInfo, args):
        keys = (c.mysql_local_data_collection_enabled, c.hostname, c.port,
                c.username, c.password, c.mysql_file_monitor_enabled,
                c.start_date,)
        stanza = c.mysql_data_collection_settings
        settings = self._getSettings(stanza, args, keys, confInfo)

        if utils.is_true(settings[c.mysql_local_data_collection_enabled]):
            required = (c.hostname, c.port, c.username, c.password,)
            for key in required:
                if not settings.get(key):
                    msg = "{} is required, but it is not configured.".format(
                        key)
                    _LOGGER.error(msg)
                    raise Exception(msg)

            start_date = settings.get(c.start_date)
            if start_date:
                try:
                    time.strptime(start_date, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    msg = ('Invalid bin log start datetime={}, expect '
                           '"%Y-%m-%d %H:%M:%S" format').format(start_date)
                    _LOGGER.error(msg)
                    raise Exception(msg)

        self._encryptCreds(settings)
        self.writeConf(self.conf_file, stanza, settings)

    def _handleUpdateDBXSettings(self, confInfo, args):
        keys = (c.mysql_db_creds, c.mysql_dbx_enabled)
        stanza = c.mysql_dbx_settings
        settings = self._getSettings(stanza, args, keys, confInfo)

        db_creds = settings.get(c.mysql_db_creds)
        if db_creds:
            # user|pass|db|host1:3307,host2,...; or
            # user|pass|host1:3307,host2,...;
            msg = ("Invalid format of MySQL database's username,password "
                   "and host port")
            db_creds = db_creds.split(c.rec_sep)
            for db_cred in db_creds:
                if not db_cred:
                    continue

                cred = db_cred.split(c.cred_sep)
                if len(cred) not in (3, 4):
                    _LOGGER.error(msg)
                    raise Exception(msg)
        
        self._encryptDBXCreds(settings)
        self.writeConf(self.conf_file, stanza, settings)

    def _decryptCreds(self, confDict):
        stanza = c.mysql_data_collection_settings
        if not confDict.get(stanza):
            return

        account = confDict[stanza]
        encrypted = all(account.get(k) == self.encrypted
                        for k in (c.username, c.password))
        if encrypted:
            _LOGGER.info("decrypting")
            password = self.mgr.get_clear_password(account[c.hostname],
                                              self.dummy, self.appName)
            if password:
                user_pass = password.split(self.userpass_sep)
                account[c.username], account[c.password] = user_pass


admin.init(ConfigApp, admin.CONTEXT_APP_ONLY)
