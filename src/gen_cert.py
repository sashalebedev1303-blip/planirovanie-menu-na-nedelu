# -*- coding: utf-8 -*-
"""
Генератор самоподписанного SSL-сертификата для запуска TastyWeek по HTTPS.

Использование:
    python gen_cert.py                 # сертификат в папку certs/ рядом со скриптом
    python gen_cert.py 192.168.1.50    # дополнительно покрыть свой IP (например, для телефона)

Что создаёт:
    certs/cert.pem  - сам сертификат (его можно установить в Windows, чтобы
                      браузер не показывал предупреждение)
    certs/key.pem   - закрытый ключ (никому не передавайте его)

Сертификат действует 10 лет и покрывает: localhost, 127.0.0.1, ::1,
имя компьютера и все его локальные IP-адреса (Wi-Fi и т.п.).
"""
import ipaddress
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _local_ips():
    """Собирает все IPv4-адреса этого компьютера."""
    ips = {"127.0.0.1"}
    try:
        # IP основного сетевого интерфейса (маршрут "в интернет")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ips.add(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return ips


def _ensure_cryptography():
    """Импортирует cryptography, при необходимости устанавливает её."""
    try:
        import cryptography  # noqa: F401
        return
    except ImportError:
        pass

    # ВАЖНО: внутри собранного exe (PyInstaller) запускать pip нельзя!
    # Там sys.executable - это сам TastyWeek.exe, и попытка "установить
    # библиотеку" превратится в бесконечный запуск самого exe.
    # Поэтому в frozen-режиме честно сообщаем об ошибке наверх.
    if getattr(sys, "frozen", False):
        raise RuntimeError(
            "В exe-сборке отсутствует библиотека cryptography. "
            "Установите её в проекте командой:  "
            ".venv\\Scripts\\pip install cryptography   "
            "и пересоберите exe:  .venv\\Scripts\\python build_app.py"
        )

    print("Библиотека cryptography не найдена. Устанавливаю...")
    r = subprocess.run(
        [sys.executable, "-m", "pip", "install", "cryptography"],
        check=False,
    )
    if r.returncode != 0:
        raise RuntimeError(
            "Не удалось установить библиотеку cryptography. "
            "Установите её вручную: pip install cryptography"
        )


def generate_cert(cert_dir=None, extra_names=None):
    """
    Создаёт cert.pem и key.pem в папке cert_dir.
    Если сертификаты уже есть — просто возвращает их пути.
    Возвращает (путь_к_сертификату, путь_к_ключу).
    """
    _ensure_cryptography()

    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    if cert_dir is None:
        cert_dir = Path(__file__).parent / "certs"
    cert_dir = Path(cert_dir)
    cert_dir.mkdir(parents=True, exist_ok=True)

    cert_path = cert_dir / "cert.pem"
    key_path = cert_dir / "key.pem"

    if cert_path.exists() and key_path.exists():
        print(f"Сертификат уже существует: {cert_path}")
        return str(cert_path), str(key_path)

    # ---- какие адреса должен покрывать сертификат ----
    ip_names = set()
    dns_names = {"localhost"}
    try:
        hostname = socket.gethostname()
        if hostname:
            dns_names.add(hostname)
    except OSError:
        pass
    ip_names |= {ip for ip in _local_ips() if _is_ip(ip)}
    for n in (extra_names or []):
        if _is_ip(n):
            ip_names.add(n)
        else:
            dns_names.add(n.strip().lower())

    # ---- генерация ключа и сертификата ----
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "TastyWeek Local"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "TastyWeek"),
    ])

    now = datetime.now(timezone.utc)
    san = [x509.DNSName("localhost")]
    san += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in sorted(ip_names, key=ipaddress.ip_address)]
    san += [x509.DNSName(d) for d in sorted(dns_names) if d != "localhost"]

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    print("=" * 46)
    print("  SSL-сертификат успешно создан!")
    print("=" * 46)
    print(f"  Сертификат: {cert_path}")
    print(f"  Ключ:       {key_path}")
    print(f"  Покрывает:  localhost, {', '.join(sorted(ip_names | dns_names - {'localhost'}))}")
    print(f"  Действует:  10 лет (до {now + timedelta(days=3650):%d.%m.%Y})")
    print("=" * 46)
    return str(cert_path), str(key_path)


def _is_ip(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


if __name__ == "__main__":
    try:
        generate_cert(extra_names=sys.argv[1:])
    except Exception as e:
        print("ОШИБКА:", e)
        print("Если проблема повторяется - напишите об этом помощнику.")
        input("Нажмите Enter для выхода...")
