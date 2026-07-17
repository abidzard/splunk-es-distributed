import re
import subprocess

import ta_util2.log as log
import mysql_consts as c

_LOGGER = log.Logs().get_logger(c.mysql_log)


def get_mysql_variables(config):
    _LOGGER.info("Getting mysql global variables")
    host = config.get(c.hostname, "localhost")
    if not host:
        host = "localhost"

    port = config.get(c.port, "3306")
    if not port:
        port = "3306"

    mysql = ["mysql", "--host={}".format(host), "--port={}".format(port),
             "--user={}".format(config[c.username]),
             "--password={}".format(config[c.password]),
             "-e", "SHOW VARIABLES"]
    p = subprocess.Popen(mysql, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = p.communicate()
    if not stdout and stderr:
        msg = "Failed to get mysql global variables, reason={}".format(stderr)
        _LOGGER.error(msg)
        raise Exception(msg)

    mysql_vars = {}
    stdout = stdout.decode()
    pat = re.compile(r"([\S]+)\s*(.*)")
    for lin in stdout.split("\n"):
        m = pat.search(lin)
        if m:
            mysql_vars[m.group(1)] = m.group(2).strip()

    return mysql_vars
