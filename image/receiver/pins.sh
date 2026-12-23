# Sourced by fetch.sh and install.sh. Keep full Git object IDs for every input.
readsb_commit=321931802d89f1695a38f6dfb0a64ba5c1211be4
tar1090_commit=5d59b1ba2c5e30eb23f1161940367b7767f10ad5
earth_commit=ca96624a56bd078437bca8184e78163e5039ad19
declare -A earth_blobs=(
    [ne_50m_land.geojson]=c412c52b5286ba727dcb7047ecd6080bcbeb8298
    [ne_50m_admin_0_boundary_lines_land.geojson]=f2da10de881015c7182951b59a75b1e4e27356c6
    [ne_50m_admin_1_states_provinces_lines.geojson]=41da0731acea59ed0ffc499e517e185a0d033a14
)
check_earth() {
    local directory=$1 file
    for file in "${!earth_blobs[@]}"; do
        if [[ $(git hash-object --no-filters "$directory/$file") != "${earth_blobs[$file]}" ]]; then
            echo "Incorrect Natural Earth source: $file" >&2
            return 1
        fi
    done
}
