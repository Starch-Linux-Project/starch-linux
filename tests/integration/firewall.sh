#!/usr/bin/env bash
# Use a private router namespace and two isolated endpoints.
set -euo pipefail
rules=$(realpath "$(dirname "$0")/../../archiso/profile/airootfs/etc/nftables.conf")
exec unshare --user --map-root-user --net --mount --pid --fork bash -eu -o pipefail -c '
    mount --make-rprivate /
    mount -t proc proc /proc
    unshare --net sleep infinity &
    guest=$!
    unshare --net sleep infinity &
    peer=$!
    for p in "$guest" "$peer"; do
        for ((i=0; i<100; i++)); do
            [[ /proc/$p/ns/net -ef /proc/self/ns/net ]] || break
            sleep .01
        done
    done
    for spec in "g $guest 1" "p $peer 2"; do
        read -r dev pid subnet <<< "$spec"
        ip link add "$dev" type veth peer name eth0 netns "$pid"
        ip addr add "10.91.$subnet.1/24" dev "$dev"
        ip link set "$dev" up
        nsenter -t "$pid" -n ip addr add "10.91.$subnet.2/24" dev eth0
        nsenter -t "$pid" -n ip link set eth0 up
        nsenter -t "$pid" -n ip route add default via "10.91.$subnet.1"
    done
    echo 1 > /proc/sys/net/ipv4/ip_forward
    nft add table inet guest_policy
    nft "add chain inet guest_policy forward { type filter hook forward priority filter; policy drop; }"
    nft add rule inet guest_policy forward iifname g oifname p accept
    nft add rule inet guest_policy forward ct state established,related accept
    nft -f "$1"
    nft -f "$1"
    nft destroy table inet starch_filter
    nft -f "$1"
    nft list table inet guest_policy
    nsenter -t "$guest" -n ping -c1 -W2 10.91.2.2
' firewall "$rules"
