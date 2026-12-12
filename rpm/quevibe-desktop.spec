Name:           quevibe-desktop
Version:        0.1.0
Release:        1%{?dist}
Summary:        Stream GNOME screens to a Meta Quest (QueVibe)
License:        MIT
URL:            https://github.com/Jerry256254/QueVibe
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3-gobject gtk4 libadwaita pipewire avahi avahi-tools tailscale \
                gstreamer1-plugins-base gstreamer1-plugins-good \
                gstreamer1-plugins-bad gstreamer1-plugins-ugly \
                python3-aiohttp python3-numpy python3-av python3-aiortc

%description
QueVibe desktop captures monitors of a GNOME (Wayland) session via
xdg-desktop-portal/PipeWire and streams them as WebRTC video to a Meta Quest,
where each monitor appears as a floating window. Works over LAN or remotely
via Tailscale. PCs running this app are discoverable via mDNS (_quevibe._tcp).

%prep
%setup -q

%build
# pure Python — nothing to compile

%install
mkdir -p %{buildroot}%{_datadir}/quevibe-desktop
cp -a quevibe %{buildroot}%{_datadir}/quevibe-desktop/
mkdir -p %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/quevibe-desktop <<'EOF'
#!/bin/sh
PYTHONPATH=/usr/share/quevibe-desktop exec python3 -m quevibe "$@"
EOF
chmod 0755 %{buildroot}%{_bindir}/quevibe-desktop
mkdir -p %{buildroot}%{_datadir}/applications
install -m0644 quevibe-desktop.desktop \
    %{buildroot}%{_datadir}/applications/com.quevibe.Desktop.desktop

%files
%{_datadir}/quevibe-desktop/
%{_bindir}/quevibe-desktop
%{_datadir}/applications/com.quevibe.Desktop.desktop
