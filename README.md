# Home Server
 
Raspberry Pi 3A+ (512 MB de RAM, solo wifi, un puerto USB) con una USB de 64 GB para guardar fotos y PDFs.
 
Datos de esta casa (cámbialos si algo cambia):
 
| Dato | Valor |
|---|---|
| Red de la casa | `192.168.68.0/24` |
| IP del Pi (fija en el router) | `192.168.68.86` |
| Usuario del Pi | `luis` |
| Disco USB | `/dev/sda1` → montado en `/mnt/disk` |
 
Regla de oro: **después de cada paso, haz la comprobación (✅)** antes de seguir.
 
---
 
## 0. Base
 
```bash
sudo apt update && sudo apt full-upgrade -y
```
 
En el router, haz una *DHCP reservation* para que el Pi siempre tenga `192.168.68.86`.
 
✅ `hostname -I` muestra `192.168.68.86`.
 
## 1. SSH con llaves y firewall
 
Desde tu laptop: `ssh-keygen -t ed25519` y `ssh-copy-id luis@192.168.68.86`.
**Prueba que entras con la llave ANTES de desactivar la contraseña.**
 
Firewall: primero permite SSH y **después** activa (al revés te quedas fuera):
 
```bash
sudo apt install -y ufw unattended-upgrades
sudo ufw allow from 192.168.68.0/24 to any port 22 proto tcp
sudo ufw enable
```
 
Cada servicio nuevo necesita su regla, siempre con la red correcta (`192.168.68.0/24`, no `192.168.1.0/24`).
 
✅ `sudo ufw status` solo muestra reglas con `192.168.68.0/24`.
 
## 2. Montar la USB (el paso donde salió mal la primera vez)
 
Identifica el disco. Debe ser el de ~58-64 GB, normalmente `sda`:
 
```bash
lsblk -f
```
 
Formatea (**BORRA TODO**), crea el punto de montaje y bloquéalo para que nada se pueda guardar ahí si la USB no está montada:
 
```bash
sudo umount /dev/sda1 2>/dev/null
sudo mkfs.ext4 -L disk /dev/sda1
sudo mkdir -p /mnt/disk
sudo chattr +i /mnt/disk
```
 
Agrega la USB al `fstab` **sin copiar la UUID a mano** (así no queda el texto de ejemplo `TU-UUID`):
 
```bash
UUID=$(sudo blkid -s UUID -o value /dev/sda1)
echo "UUID=$UUID /mnt/disk ext4 defaults,nofail 0 2" | sudo tee -a /etc/fstab
sudo systemctl daemon-reload
sudo mount -a
sudo chown luis:luis /mnt/disk
```
 
✅ `df -h /mnt/disk` debe decir `/dev/sda1` (no `/dev/mmcblk0p2`, que es la microSD).
✅ Reinicia (`sudo reboot`) y vuelve a correr `df -h /mnt/disk`. Debe seguir en `/dev/sda1`.
 
Por qué: `nofail` hace que un fallo de montaje no avise en el arranque, y sin el `chattr +i` los programas guardan en la microSD sin que te des cuenta. Con `+i`, si la USB no está montada, escribir en `/mnt/disk` da error en vez de guardar en el lugar equivocado.
 
## 3. Fotos por Samba
 
```bash
sudo apt install -y samba
mkdir -p /mnt/disk/photos
sudo nano /etc/samba/smb.conf
```
 
Agrega al final:
 
```
[photos]
path = /mnt/disk/photos
read only = no
valid users = luis
```
 
```bash
sudo smbpasswd -a luis
sudo systemctl restart smbd
sudo ufw allow from 192.168.68.0/24 to any port 445 proto tcp
```
 
`valid users` es un usuario real del Pi (no la palabra `users`). No hace falta `chgrp` ni `chmod 2775`: la carpeta ya es de `luis`.
 
✅ En PowerShell: `Test-NetConnection 192.168.68.86 -Port 445` → `TcpTestSucceeded : True`.
✅ En el Explorador de Windows: `\\192.168.68.86\photos`.
 
## 4. Página web (nginx)
 
```bash
sudo apt install -y nginx
sudo ufw allow from 192.168.68.0/24 to any port 80 proto tcp
```
 
En `/etc/nginx/sites-available/default`, dentro de `server { }`:
 
```
allow 192.168.68.0/24;
deny all;
```
 
```bash
sudo nginx -t && sudo systemctl reload nginx
```
 
✅ `http://192.168.68.86` abre desde tu laptop.
 
## 5. Página para subir PDFs de laboratorio
 
```bash
sudo apt install -y python3-flask
sudo ufw allow from 192.168.68.0/24 to any port 8000 proto tcp
```
 
Copia `app.py` desde tu laptop: `scp app.py luis@192.168.68.86:~`
 
```bash
python3 ~/app.py
```
 
✅ `http://192.168.68.86:8000` abre, subes un PDF y aparece en `/mnt/disk/general/laboratorios/pdfs/`.
 
Para que arranque sola, crea `/etc/systemd/system/labs.service`:
 
```
[Unit]
Description=Pagina para subir PDFs de laboratorio
After=network.target local-fs.target
 
[Service]
User=luis
WorkingDirectory=/home/luis
Environment=LABS_DIR=/mnt/disk
ExecStart=/usr/bin/python3 /home/luis/app.py
Restart=always
RestartSec=10
 
[Install]
WantedBy=multi-user.target
```
 
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now labs
```
 
✅ `sudo systemctl status labs --no-pager | head -5` dice `active (running)`.
 
## Pendientes (TODO)
 
- Separar los PDFs por persona (un usuario por familiar, con su carpeta y login).
- Convertir los PDFs a Excel.
- Descargar el zip de Google Fotos (Takeout) y copiarlo a `/mnt/disk/photos`; sincronizar lo nuevo con Syncthing desde el celular.
- VPN para Netflix fuera de casa (WireGuard con PiVPN o Tailscale exit node).
- Nombre fácil para la casa (DNS local) en vez de la IP.
- Un segundo respaldo de las fotos: un solo disco no es un backup.
 
