# WSGI module for use with Apache mod_wsgi or gunicorn

# # uncomment the following lines for logging
# # create a log.ini with `mapproxy-util create -t log-ini`
# from logging.config import fileConfig
# import os.path
# fileConfig(r'/mapproxy/config/log.ini', {'here': os.path.dirname(__file__)})

import os

from mapproxy.wsgiapp import make_wsgi_app

from cache_headers import browser_cache_headers

# Set by run.sh, which generates the file
config_file = os.environ.get("SWI_MAPPROXY_CONFIG_FILE", "/mapproxy/config/mapproxy.yaml")
application = browser_cache_headers(make_wsgi_app(config_file))
