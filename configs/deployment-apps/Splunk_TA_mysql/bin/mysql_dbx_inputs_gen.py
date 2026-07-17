import import_declare_test
import json
import ta_util2.log as log
import ta_util2.configure as conf
import mysql_consts as c


_LOGGER = log.Logs().get_logger(c.mysql_log)


class DbxInputsGenerator(object):

    def __init__(self, server_uri, session_key, db_type,
                 index, db_input_template):
        self._server_uri = server_uri
        self._session_key = session_key
        self._conf_mgr = conf.ConfManager(server_uri, session_key)
        self._db_type = db_type
        if db_input_template.endswith(".conf"):
            db_input_template = db_input_template[:-5]
        self._db_input_template = db_input_template
        self._index = index
        self.headers = { 
                "Content-Type": "application/json" 
            }

    def generate_dbx_inputs(self, user, appname, host_creds):
        """
        @user: ACL user
        @appname: appname
        @host_creds: is a {hostname: (user, pass)} dict
        """

        # 1) create db identities
        self.create_identities(user, appname, host_creds)

        # 2) create db connections
        self.create_connections(user, appname, host_creds)

        # 3) create db inputs
        self.create_db_input(user, appname, host_creds)

    def create_identities(self, user, appname, host_creds):
        for host, (username, password, _) in host_creds.items():
            if ":" in host:
                host = host.split(":")[0]

            payload = {
                c.username: username,
                c.password: password,
                "name": host,
            }

            msg = "Failed to create DBXs identities for {}".format(host)
            
            if self._conf_mgr.get_data_input(user, appname, "identities", host):
                self._conf_mgr.delete_data_input(user, appname, "identities", host)
            res = self._conf_mgr.create_data_input(user, appname, "identities", payload, self.headers)
            if not res:
                raise Exception(msg)

    def create_connections(self, user, appname, host_creds):
        for host, (_, _, db) in host_creds.items():
            port = 3306
            if ":" in host:
                host, port = host.split(":")

            payload = {
                "identity": host,
                "host": host,
                "port": port,
                "database": db,
                "name": host,
                "connection_type": self._db_type,
            }

            msg = "Failed to create DBX connection for {}".format(host)

            if self._conf_mgr.get_data_input(user, appname, "connections", host):
                self._conf_mgr.delete_data_input(user, appname, "connections", host)
            res = self._conf_mgr.create_data_input(user, appname, "connections", payload, self.headers)
            if not res:
                raise Exception(msg)

    def handle_stanza(self, stanza, host):
        for key, value in stanza.items():
            if value and "template" in value:
                stanza[key] = value.replace("template", host)

        if "name" in stanza:
            stanza["name"] = stanza["name"].replace("template", host)
        elif "stanza" in stanza:
            stanza["name"] = stanza["stanza"].replace("template", host)
        stanza["index"] = self._index
        return stanza

    def create_db_input(self, user, appname, host_creds):
        for host, (_, _, _) in host_creds.items():
            if ":" in host:
                host, _ = host.split(":")
            stanzas = self._conf_mgr.get_conf(user, appname, self._db_input_template)
            for stanza in stanzas:
                stanza = self.handle_stanza(stanza, host)
                _LOGGER.info(stanza)
                payload = {
                    "connection": stanza.get("connection"),
                    "description": stanza.get("description"),
                    "disabled": stanza.get("disabled"),
                    "index": stanza.get("index"),
                    "max_rows" : stanza.get("max_rows"),
                    "interval": stanza.get("interval"),
                    "mode": stanza.get("mode"),
                    "name": stanza.get("name"),
                    "query": stanza.get("query"),
                    "source":stanza.get("source"),
                    "sourcetype": stanza.get("sourcetype"),
                    "timestampType": "current",
                    "ui_query_catalog": stanza.get("ui_query_catalog"),
                    "ui_query_mode": stanza.get("ui_query_mode"),
                    "ui_query_schema": stanza.get("ui_query_schema")
                }
                stanza_name = payload["name"]
                if self._conf_mgr.get_data_input(user, appname, "inputs", stanza_name):
                    self._conf_mgr.delete_data_input(user, appname, "inputs", stanza_name)
                res = self._conf_mgr.create_data_input(user, appname, "inputs", payload, self.headers)

                if not res:
                    _LOGGER.error("Failed to create database input for %s",
                                stanza_name)


if __name__ == "__main__":
    import ta_util2.credentials as cred

    server_uri = "https://localhost:8089"
    session_key = cred.CredentialManager.get_session_key("admin", "admin")
    db_type = "mysql"
    index = "main"
    db_input_template = "mysql_dbx"
    user = "nobody"
    appname = "Splunk_TA_mysql"
    host_creds = {
        "127.0.0.1": ("hydra", "hydra", "hydra"),
        "localhost": ("hydra", "hydra", "hydra"),
        "172.16.107.153": ("hydra", "hydra", "hydra"),
    }

    gen = DbxInputsGenerator(server_uri, session_key,
                              db_type, index, db_input_template)

    gen.create_db_input(user, appname, host_creds)
