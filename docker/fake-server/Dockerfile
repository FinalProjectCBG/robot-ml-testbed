# The testbed's fake remote machine (ticket 48): an SSH server, Debian's Python with numpy, and fake Slurm
# (sbatch, squeue, scancel, sacct). Built and started by scripts/fake_server.py, which publishes SSH on
# 127.0.0.1 only and copies in the server's own keys before it starts (they are never in the image).
FROM python:3.12-slim-bookworm

# The remote machine's Python is Debian's /usr/bin/python3, whose numpy comes from apt (no pip download).
RUN apt-get update \
 && apt-get install -y --no-install-recommends openssh-server procps python3-numpy \
 && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_*

# One user, "tester", who logs in with the key scripts/fake_server.py made (no password: '*' is not a locked account).
RUN useradd --create-home --shell /bin/bash tester && usermod -p '*' tester \
 && mkdir -p /etc/fake-server /run/sshd /var/lib/fake-slurm /home/tester/.ssh /home/tester/runs \
 && chmod 700 /home/tester/.ssh \
 && echo 6 > /var/lib/fake-slurm/queue_seconds \
 && chown -R tester:tester /var/lib/fake-slurm /home/tester/.ssh /home/tester/runs

COPY fake_slurm.py /opt/fake-slurm/fake_slurm.py
RUN chmod 755 /opt/fake-slurm/fake_slurm.py \
 && for command in sbatch squeue scancel sacct; do ln -s /opt/fake-slurm/fake_slurm.py /usr/local/bin/$command; done

COPY sshd_config /etc/ssh/sshd_config.d/fake-server.conf
COPY entrypoint.sh /usr/local/sbin/fake-server-entrypoint
# The stand-in VLA model (in the allowed model folder) and the stand-in simulator it is tested in.
COPY --chown=tester:tester home/ /home/tester/
RUN chmod 755 /usr/local/sbin/fake-server-entrypoint

EXPOSE 22
ENTRYPOINT ["/usr/local/sbin/fake-server-entrypoint"]
