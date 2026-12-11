#!/bin/sh
# Put the keys scripts/fake_server.py copied in (docker cp, before start) where sshd reads them, then run sshd.
set -e
install -m 600 -o root -g root /etc/fake-server/ssh_host_ed25519_key /etc/ssh/ssh_host_ed25519_key
install -m 644 -o root -g root /etc/fake-server/ssh_host_ed25519_key.pub /etc/ssh/ssh_host_ed25519_key.pub
install -m 600 -o tester -g tester /etc/fake-server/authorized_keys /home/tester/.ssh/authorized_keys
exec /usr/sbin/sshd -D -e
