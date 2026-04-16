FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# Install base packages
RUN apt-get update && apt-get install -y \
    wget tar xz-utils \
    xfce4 xfce4-goodies \
    x11vnc xvfb \
    dbus-x11 \
    supervisor \
    libglib2.0-bin \
    && rm -rf /var/lib/apt/lists/*

# Download latest Firefox from Mozilla
RUN wget -O /tmp/firefox.tar.xz "https://download.mozilla.org/?product=firefox-latest&os=linux64&lang=en-US" \
    && tar -xf /tmp/firefox.tar.xz -C /opt/ \
    && ln -s /opt/firefox/firefox /usr/bin/firefox \
    && rm /tmp/firefox.tar.xz

# --- Firefox Hardening: Policies ---
RUN mkdir -p /opt/firefox/distribution && \
    echo '{\
  "policies": {\
    "DisableTelemetry": true,\
    "DisableFirefoxStudies": true,\
    "DisablePocket": true,\
    "DisableFirefoxAccounts": true,\
    "DisableUpdate": true\
  }\
}' > /opt/firefox/distribution/policies.json

# --- Firefox Hardening: Background Requests ---
RUN mkdir -p /opt/firefox/browser/defaults/preferences && \
    echo 'pref("general.config.filename", "firefox.cfg");\
pref("general.config.obscure_value", 0);' \
    > /opt/firefox/browser/defaults/preferences/autoconfig.js

RUN echo 'pref("browser.safebrowsing.malware.enabled", false);\
pref("browser.safebrowsing.phishing.enabled", false);\
pref("browser.safebrowsing.downloads.enabled", false);\
pref("browser.safebrowsing.provider.google.updateURL", "");\
pref("browser.safebrowsing.provider.google.gethashURL", "");\
pref("browser.safebrowsing.provider.google.reportURL", "");\
pref("app.update.enabled", false);\
pref("browser.search.update", false);\
pref("extensions.update.enabled", false);\
pref("network.prefetch-next", false);\
pref("network.dns.disablePrefetch", true);' \
    > /opt/firefox/firefox.cfg

# Firefox launcher wrapper
RUN echo '#!/bin/bash\n\
/opt/firefox/firefox --setenv HTTP_PROXY="$HTTP_PROXY" --setenv HTTPS_PROXY="$HTTPS_PROXY" --setenv NO_PROXY="$NO_PROXY"\n\
' > /usr/local/bin/firefox-proxy && \
    chmod +x /usr/local/bin/firefox-proxy

# Add Firefox desktop shortcut for root
RUN mkdir -p /root/Desktop && \
    echo "[Desktop Entry]\n\
Version=1.0\n\
Name=Firefox (Proxy)\n\
Comment=Browse the Web via Proxy\n\
Exec=/usr/local/bin/firefox-proxy\n\
Icon=/opt/firefox/browser/chrome/icons/default/default128.png\n\
Terminal=false\n\
Type=Application\n\
Categories=Network;WebBrowser;" \
    > /root/Desktop/firefox.desktop && \
    chmod +x /root/Desktop/firefox.desktop

USER root
RUN mkdir -p /var/log/supervisor

COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf

# Script to set VNC password before supervisord starts
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 5900
CMD ["/entrypoint.sh"]
