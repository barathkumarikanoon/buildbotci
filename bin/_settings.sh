# Sourced by the scripts in bin/ (it is not a command). It reads the settings file and gives every script the same
# strict rules: nothing has a default, so a setting that is missing stops the script with an error that names it.
#
#   ci_load             loads the file that CI_ENV names (CI_ENV itself must be set)
#   ci_value NAME       prints the setting NAME; a path written as ~/x or $HOME/x is expanded; stops when it is not set

ci_load() {
    set -a
    . "${CI_ENV:?CI_ENV is not set. Name the settings file, for example: export CI_ENV=/path/to/bb-master.env}"
    set +a
}

ci_value() {
    local value="${!1:-}"
    if [ -z "$value" ]; then
        echo "$1 is not set. Put it in the settings file (${CI_ENV:-CI_ENV})." >&2
        exit 1
    fi
    value="${value/#\~/$HOME}"
    value="${value/#\$HOME/$HOME}"
    printf '%s' "$value"
}
