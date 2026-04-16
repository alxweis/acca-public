#!/bin/bash
# Create VNC password file from ENV var
mkdir -p /root/.vnc
x11vnc -storepasswd "$VNC_PASSWORD" /root/.vnc/passwd

# Start supervisor
exec /usr/bin/supervisord
