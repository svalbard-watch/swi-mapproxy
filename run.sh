#!/bin/bash

echo "Starting MapProxy initialization script..."

# Everything lives under /mapproxy in the image; the tests point SWI_MAPPROXY_HOME elsewhere.
HOME_DIR=${SWI_MAPPROXY_HOME:-/mapproxy}
# Everything this script writes, apart from the data and metadata volumes. With a read-only root
# filesystem, point it at a tmpfs: SWI_MAPPROXY_RUN_DIR=/run/mapproxy
RUN_DIR=${SWI_MAPPROXY_RUN_DIR:-$HOME_DIR}
CONFIG_DIR="$RUN_DIR/swi-mapproxy-configuration"

# Set default repository if SWI_MAPPROXY_CONFIG_REPO is not defined
REPO_URL=${SWI_MAPPROXY_CONFIG_REPO:-"https://github.com/svalbard-watch/swi-mapproxy-configuration.git"}
echo "Using repository URL: $REPO_URL"

# The version of the configuration to run: a tag or a commit of the configuration repository,
# set by the deployment so that a configuration change goes through its release flow.
CONFIG_REF=${SWI_MAPPROXY_CONFIG_REF:-}

# The only variables envsubst fills in mapproxy.yaml, so no other environment variable (a
# secret of this container, for example) can end up in the generated configuration.
CONFIG_VARS=${SWI_MAPPROXY_CONFIG_VARS:-'$MAPPROXY_REDIS_HOST $MAPPROXY_REDIS_PORT $MAPPROXY_REDIS_USERNAME $MAPPROXY_REDIS_PASSWORD'}

# Clone or update the configuration repository
if [ -d "$CONFIG_DIR/.git" ]; then
    echo "Updating existing configuration repository..."
    git -C "$CONFIG_DIR" fetch --quiet --tags --force origin \
        || echo "WARNING: could not fetch the configuration repository, using the local copy"
else
    echo "Cloning configuration repository..."
    git clone --quiet "$REPO_URL" "$CONFIG_DIR" \
        || echo "WARNING: could not clone the configuration repository"
fi

# Check out the pinned version, or follow the default branch while none is set
if [ -n "$CONFIG_REF" ]; then
    echo "Checking out configuration version $CONFIG_REF"
    COMMIT=$(git -C "$CONFIG_DIR" rev-parse --verify --quiet "$CONFIG_REF^{commit}")
    if [ -z "$COMMIT" ] || ! git -C "$CONFIG_DIR" checkout --quiet --detach "$COMMIT"; then
        echo "ERROR: cannot check out SWI_MAPPROXY_CONFIG_REF=$CONFIG_REF from $REPO_URL" >&2
        exit 1
    fi
elif [ -d "$CONFIG_DIR/.git" ]; then
    echo "WARNING: SWI_MAPPROXY_CONFIG_REF is not set, following the default branch"
    git -C "$CONFIG_DIR" checkout --quiet --detach origin/HEAD \
        || echo "WARNING: could not check out the default branch"
fi
if [ -d "$CONFIG_DIR/.git" ]; then
    echo "Configuration at $(git -C "$CONFIG_DIR" rev-parse HEAD)"
fi

# uwsgi from user config, or the image's default. Never from the configuration repository:
# it holds MapProxy data only, and uwsgi.ini decides what the server runs.
echo "Setting up uwsgi configuration..."
if [ -f "$HOME_DIR/user_config/uwsgi.ini" ]; then
    echo "Using uwsgi configuration from user_config"
    UWSGI_INI="$HOME_DIR/user_config/uwsgi.ini"
else
    echo "Using default uwsgi configuration"
    UWSGI_INI="$HOME_DIR/uwsgi.ini.default"
fi

# Generate mapproxy.yaml configuration
echo "Setting up mapproxy configuration..."
if [ -f "$HOME_DIR/user_config/mapproxy.yaml" ]; then
    echo "Using mapproxy configuration from user_config"
    SOURCE="$HOME_DIR/user_config/mapproxy.yaml"
elif [ -f "$CONFIG_DIR/mapproxy.yaml" ]; then
    echo "Using mapproxy configuration from repository"
    SOURCE="$CONFIG_DIR/mapproxy.yaml"
else
    echo "Using default mapproxy configuration"
    SOURCE="$HOME_DIR/user_config/mapproxy.yaml.default"
fi
mkdir -p "$RUN_DIR/config"
envsubst "$CONFIG_VARS" < "$SOURCE" > "$RUN_DIR/config/mapproxy.yaml"
# Where config.py, the WSGI module, reads it
export SWI_MAPPROXY_CONFIG_FILE="$RUN_DIR/config/mapproxy.yaml"

# Copy Metadata if exists
if [ -d "$CONFIG_DIR/metadata" ]; then
    echo "Copying metadata files..."
    mkdir -p "$HOME_DIR/metadata"
    cp -r "$CONFIG_DIR/metadata/"* "$HOME_DIR/metadata/"
fi

mkdir -p "$HOME_DIR/data/"
touch "$HOME_DIR/data/reload.trigger"

echo "Starting MapProxy server..."
uwsgi --ini "$UWSGI_INI"
