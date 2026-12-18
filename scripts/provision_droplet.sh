#!/usr/bin/env bash
# Prepara un Droplet Ubuntu 24.04 recién creado (ejecutar como root una sola vez):
#   curl -fsSL https://raw.githubusercontent.com/<usuario>/<repo>/main/scripts/provision_droplet.sh | bash
# o copiarlo al servidor y ejecutar: bash provision_droplet.sh
set -euo pipefail

echo "==> Actualizando el sistema"
apt-get update -y && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y
apt-get install -y ca-certificates curl git ufw fail2ban unattended-upgrades

echo "==> Docker"
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker

echo "==> Swap de 2 GB (el Droplet de 1-2 GB lo necesita para compilar y para picos de memoria)"
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
  sysctl vm.swappiness=10 && echo 'vm.swappiness=10' > /etc/sysctl.d/99-swap.conf
fi

echo "==> Firewall: solo SSH, HTTP y HTTPS"
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo "==> Actualizaciones de seguridad automáticas"
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "==> Usuario de despliegue 'osfin'"
if ! id osfin >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" osfin
  usermod -aG docker osfin
  mkdir -p /home/osfin/.ssh
  [ -f /root/.ssh/authorized_keys ] && cp /root/.ssh/authorized_keys /home/osfin/.ssh/
  chown -R osfin:osfin /home/osfin/.ssh && chmod 700 /home/osfin/.ssh
fi

echo "==> Listo. Siguiente paso (como usuario osfin):"
echo "    git clone <url-del-repo> ~/osfin && cd ~/osfin && cp .env.example .env && nano .env"
echo "    docker compose up -d --build && docker compose exec web python manage.py crear_superadmin"
