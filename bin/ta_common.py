"""Runtime helpers: read an account (secrets decrypted by Splunk), the proxy settings and the log level."""
import logging
from solnlib import conf_manager, log

ADDON = "TA-windsurf_analytics_for_splunk"
PREFIX = "ta_windsurf_analytics_for_splunk"


def _cfm(session_key, conf):
    return conf_manager.ConfManager(session_key, ADDON, realm="__REST_CREDENTIAL__#%s#configs/conf-%s" % (ADDON, conf))


def get_account(session_key, name):
    return _cfm(session_key, PREFIX + "_account").get_conf(PREFIX + "_account").get(name)


def get_settings(session_key):
    try:
        return _cfm(session_key, PREFIX + "_settings").get_conf(PREFIX + "_settings").get_all()
    except Exception:  # settings not saved yet
        return {}


def proxies_from(settings):
    """requests-style proxies dict from the Proxy tab (None when disabled)."""
    p = (settings or {}).get("proxy") or {}
    if str(p.get("proxy_enabled", "0")).lower() not in ("1", "true") or not p.get("proxy_url"):
        return None
    scheme = "socks5h" if p.get("proxy_type") in ("socks5", "socks5h") and str(p.get("proxy_rdns", "0")) in ("1", "true") else (p.get("proxy_type") or "http")
    auth = ""
    if p.get("proxy_username"):
        from urllib.parse import quote
        auth = quote(p["proxy_username"], safe="") + ":" + quote(p.get("proxy_password") or "", safe="") + "@"
    url = "%s://%s%s:%s" % (scheme, auth, p["proxy_url"], p.get("proxy_port") or "8080")
    return {"http": url, "https": url}


def logger_for(session_key, name):
    logger = log.Logs().get_logger(ADDON.lower() + "_" + name)
    try:
        level = conf_manager.get_log_level(logger=logger, session_key=session_key, app_name=ADDON, conf_name=PREFIX + "_settings")
        logger.setLevel(level)
    except Exception:
        logger.setLevel(logging.INFO)
    return logger
