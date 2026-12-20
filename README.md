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
 
✅ `sudo ufw status` solo muestra reglas con `192.168.68.0/24` (y, si ya hiciste la sección 7, una para `tailscale0`).
 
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
 
## 6. Ver logs y depurar
 
Cuando algo falle, mira primero **qué está corriendo** y **qué dicen los logs**.
 
```bash
systemctl status bloodtests homeserver --no-pager     # ¿están "active (running)"?
```
 
**Logs de las páginas** (lo mismo que verías en la terminal si las corrieras a mano):
 
```bash
journalctl -u bloodtests -n 50 --no-pager     # últimas 50 líneas
journalctl -u homeserver -f                   # en vivo (Ctrl+C para salir)
journalctl -u homeserver --since "1 hour ago" # última hora
journalctl -u homeserver -p err               # solo errores
```
 
**Log del explorador de fotos** (`homeserver`): guarda los errores con todo el detalle, los archivos que no pudo leer y los intentos de entrar con clave incorrecta (con la IP). Se rota solo (1 MB x 3 copias).
 
```bash
tail -n 50 /home/luis/homeserver/explorador.log
tail -f /home/luis/homeserver/explorador.log   # en vivo
```
 
**Otros logs:**
 
| Qué | Dónde |
|---|---|
| Samba (carpeta `photos`) | `sudo ls /var/log/samba/` y `sudo tail -n 50 /var/log/samba/log.<nombre-del-aparato>` |
| nginx (página del puerto 80) | `sudo tail -n 50 /var/log/nginx/error.log` (y `access.log`) |
| Firewall (conexiones bloqueadas) | `sudo ufw logging on`, luego `sudo journalctl -k \| grep UFW` |
| Mensajes del sistema desde el arranque | `journalctl -b -p warning --no-pager` |
 
**Si una página "se crashea" o el Pi se pone lento** (solo tiene 512 MB de RAM):
 
```bash
free -h                                                        # memoria libre
journalctl -k | grep -i -E "out of memory|killed process"      # ¿el sistema mató el programa por falta de RAM?
uptime                                                         # ¿se reinició solo?
vcgencmd measure_temp                                          # temperatura
vcgencmd get_throttled                                         # 0x0 = bien; otra cosa = poca corriente o calor
df -h / /mnt/disk                                              # espacio en microSD y en la USB
```
 
Si sale `Out of memory` o `Killed process`, el programa gastó más RAM de la que hay. Por eso los videos que el navegador no reproduce (HEVC del iPhone) **no se convierten** en el Pi: solo se avisa y se usa "Descargar original".
 
**Reiniciar** (hazlo siempre después de copiar un `.py` nuevo):
 
```bash
sudo systemctl restart bloodtests
sudo systemctl restart homeserver
sudo systemctl restart smbd
```
 
**Correr una página a mano para ver el error directo** (apaga el servicio primero, para que no choque el puerto):
 
```bash
sudo systemctl stop homeserver
cd /home/luis/homeserver && python3 app.py     # Ctrl+C para salir
sudo systemctl start homeserver
```
 
✅ `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5001/` → `401` (pide clave: está cerrada).
✅ `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/` → `200`.
 
## 7. Acceso desde fuera de casa (Tailscale)
 
Tailscale crea una red privada y cifrada entre tus aparatos (Pi, celular, iPad, laptop). Desde fuera de casa entras a la Pi como si estuvieras en el wifi. **No se abre ningún puerto en el router** y las páginas siguen sin estar en internet. Es gratis para uso personal.
 
### 7.1 Instalar en la Pi (por SSH)
 
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```
 
Muestra un enlace: ábrelo en tu laptop e inicia sesión (Google, Microsoft o Apple). Activa la verificación en dos pasos en esa cuenta. Luego:
 
```bash
sudo ufw allow in on tailscale0
tailscale ip -4
```
 
- La regla de `ufw` deja entrar el tráfico de Tailscale (el firewall solo dejaba la red `192.168.68.0/24`).
- `tailscale ip -4` muestra la IP de la Pi en Tailscale: algo como `100.x.y.z`. Apúntala.
- Si usas la página de nginx (puerto 80), agrega `allow 100.64.0.0/10;` junto a `allow 192.168.68.0/24;` en `/etc/nginx/sites-available/default` y recarga: `sudo nginx -t && sudo systemctl reload nginx`.
 
**Importante:** en https://login.tailscale.com/admin/machines, en la fila de la Pi → `⋯` → **Disable key expiry**. Si no, la llave de la Pi vence a los ~6 meses y te quedas sin acceso estando fuera.
 
✅ `tailscale status` muestra la Pi (`pipeserver`) como conectada.
 
### 7.2 Instalar en el celular y el iPad
 
1. Baja la app **Tailscale** (App Store / Play Store).
2. Inicia sesión con **la misma cuenta** que usaste en la Pi.
3. Activa el interruptor para conectarte (iOS pide permiso para agregar una VPN: acéptalo).
 
La app debe estar **conectada** para entrar a la Pi. Puedes dejarla siempre encendida: en casa también funciona.
 
### 7.3 Cómo entrar desde el celular o el iPad
 
Usa la IP de Tailscale de la Pi (`100.x.y.z`) o el nombre `pipeserver` (normalmente también funciona).
 
| Qué | Dirección |
|---|---|
| Explorador de fotos (pide usuario `luis` y la clave) | `http://100.x.y.z:5001` |
| Página de laboratorios | `http://100.x.y.z:8000` |
| Carpeta `photos` (app **Archivos** del iPhone/iPad: ⋯ → *Conectarse al servidor*) | `smb://100.x.y.z` (usuario `luis`, clave de Samba) |
| Terminal (apps como Termius o Blink Shell) | `ssh luis@100.x.y.z` |
 
Tip (iPad/iPhone): abre el explorador en Safari → Compartir → **Añadir a pantalla de inicio**, y queda como una app.
 
✅ Antes de salir de casa: apaga el wifi del celular, deja Tailscale conectado y abre `http://100.x.y.z:5001` con datos móviles.
 
### 7.4 Usar la Pi como VPN (Netflix en otro país)
 
La Pi puede ser un *exit node* (nodo de salida): el tráfico de tu celular sale a internet desde la IP de tu casa.
 
```bash
echo 'net.ipv4.ip_forward=1' | sudo tee /etc/sysctl.d/99-tailscale.conf
sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
sudo tailscale up --advertise-exit-node
sudo ufw route allow in on tailscale0
```
 
Luego en https://login.tailscale.com/admin/machines → la Pi → `⋯` → **Edit route settings** → activa **Use as exit node**.
 
En el celular o iPad: app Tailscale → **Exit node** → `pipeserver`. Para dejar de usarlo, elige *None*. Mientras está activo, **todo** el tráfico del aparato pasa por tu casa.
 
Cosas a tener en cuenta:
- Una IP de casa casi nunca está bloqueada por Netflix (a diferencia de las VPN comerciales), pero Netflix puede cambiar sus reglas y sus términos no son amigables con las VPN. No hay garantía.
- La velocidad la limita la **subida** de tu internet de casa (HD ≈ 5 Mbps, 4K ≈ 25 Mbps) y que la Pi solo tiene wifi: entra y sale todo por la misma antena.
- Si en casa se va la luz o el wifi, no hay forma de arreglarlo desde fuera. Las páginas y Tailscale arrancan solos al reiniciar la Pi.
 
✅ Con el exit node activo, en el celular (con datos móviles) abre https://ifconfig.me: debe mostrar la IP pública de tu casa.
 
### 7.5 Si algo falla
 
```bash
tailscale status                    # ¿la Pi aparece conectada?
tailscale ping pipeserver           # ¿hay camino desde este aparato a la Pi? (correr en otro aparato)
sudo systemctl status tailscaled    # ¿el servicio está activo?
sudo ufw status                     # ¿existe la regla de tailscale0?
```
 
- No abre la página: revisa que la app Tailscale esté **conectada** y que uses `100.x.y.z`, no `192.168...`.
- El explorador dice "Falta crear clave.txt…" (error 503): falta el archivo `clave.txt` en `/home/luis/homeserver/` (una línea con la contraseña).
- Con el exit node no hay internet: falta la regla `ufw route`, el `ip_forward`, o no se aprobó el nodo en el panel.
 
## 8. Modificar el código a distancia
 
Funciona igual en casa que fuera: con Tailscale conectado en la laptop (sección 7), usa `pipeserver` o la IP `100.x.y.z`. No hace falta abrir nada en el router.
 
> **No uses VS Code con la extensión Remote-SSH** en la Pi: instala un programa que gasta unos 300 MB de RAM y con 512 MB tumba las páginas. Edita en la laptop y manda los cambios con uno de estos métodos.
 
### 8.1 Copiar el archivo y reiniciar
 
Desde PowerShell o Terminal, en la carpeta donde está el archivo:
 
```bash
scp app.py luis@pipeserver:/home/luis/homeserver/
ssh -t luis@pipeserver "sudo systemctl restart homeserver"
```
 
- `-t` hace falta porque `sudo` pide tu contraseña. Sin eso dice `a terminal is required`.
- Para bloodtests: cambia la carpeta y el nombre (`/home/luis/bloodtests/` y `bloodtests`). Si cambiaste `analizar_resultado.py` o `catalogo_pruebas.csv`, cópialos también.
 
✅ Ver que arrancó bien:
 
```bash
ssh luis@pipeserver "journalctl -u homeserver -n 20 --no-pager"
```
 
### 8.2 Con git (recomendado cuando tengas los repos)
 
Editas en la laptop, haces `git push`, y despliegas con una línea:
 
```bash
ssh -t luis@pipeserver "cd /home/luis/homeserver && git pull && sudo systemctl restart homeserver"
```
 
`clave.txt`, `explorador.log*` e `indice_archivos.db` están en el `.gitignore`: `git pull` no los toca. Si algo sale mal, vuelves atrás con `git revert` o `git checkout <commit> -- app.py`.
 
**Una sola vez: que la Pi pueda bajar tus repos privados de GitHub** (con una *deploy key*, una llave de solo lectura). GitHub no deja usar la misma llave en dos repos, así que se crea una por repo:
 
```bash
ssh-keygen -t ed25519 -f ~/.ssh/deploy_homeserver -N ""
ssh-keygen -t ed25519 -f ~/.ssh/deploy_bloodtests -N ""
cat ~/.ssh/deploy_homeserver.pub     # copia esto
```
 
En GitHub: el repo → **Settings → Deploy keys → Add deploy key** → pega la llave (sin marcar *Allow write access*). Repite con `deploy_bloodtests.pub` en el otro repo.
 
Luego `nano ~/.ssh/config` y agrega:
 
```
Host github-homeserver
    HostName github.com
    User git
    IdentityFile ~/.ssh/deploy_homeserver
    IdentitiesOnly yes
 
Host github-bloodtests
    HostName github.com
    User git
    IdentityFile ~/.ssh/deploy_bloodtests
    IdentitiesOnly yes
```
 
✅ `ssh -T git@github-homeserver` dice `Hi USUARIO/homeserver! You've successfully authenticated`.
 
Para conectar una carpeta que **ya existe** en la Pi con su repo (primero sube el código desde tu laptop con `git push`):
 
```bash
cd /home/luis/homeserver
git init -b main
git remote add origin git@github-homeserver:USUARIO/homeserver.git
git fetch
git reset --hard origin/main
```
 
`reset --hard` reemplaza solo los archivos que están en el repo. Los archivos que git no sigue (`clave.txt`, el log, el índice) se quedan como están. Cambia `USUARIO` por tu usuario de GitHub y `main` si tu rama se llama distinto.
 
### 8.3 Editar directo en la Pi
 
Para un cambio chico: `ssh luis@pipeserver`, luego `nano /home/luis/homeserver/app.py` (Ctrl+O guarda, Ctrl+X sale) y reinicia el servicio. Desde el iPad sirve con una app de terminal como Termius o Blink Shell. Esos cambios hechos a mano en la Pi no llegan a git: si luego haces `git pull` te puede dar conflicto.
 
## Pendientes (TODO)
 
- Separar los PDFs por persona (un usuario por familiar, con su carpeta y login).
- Convertir los PDFs a Excel.
- Descargar el zip de Google Fotos (Takeout) y copiarlo a `/mnt/disk/photos`; sincronizar lo nuevo con Syncthing desde el celular.
- Probar Netflix fuera del país con el exit node de Tailscale (sección 7.4); comprobarlo estando fuera.
- Nombre fácil para la casa (DNS local) en vez de la IP.
- Un segundo respaldo de las fotos: un solo disco no es un backup.
 
- Ver en el navegador los videos HEVC del iPhone (convertirlos a MP4 con ffmpeg). Se probó y tumbó la página por falta de RAM; resolver después (en iPhone: Ajustes → Cámara → Formatos → Más compatible).
 
 
