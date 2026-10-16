#!/usr/bin/env python3
"""Erzeugt einen WLAN-QR-Code (WLAN-Name + Passwort).

Beim Scannen mit der Handy-Kamera (iOS/Android) verbindet sich das Gerät direkt.

Benutzung:
    python3 wlan_qr.py                       # fragt Name und Passwort ab
    python3 wlan_qr.py -s MeinWLAN -p geheim # per Argumente
    python3 wlan_qr.py -s Gast --offen       # WLAN ohne Passwort
Optionen: -e WPA|WEP, --versteckt, -o datei.png

Installation: pip install "qrcode[pil]"
"""
import argparse
import getpass
import sys

import qrcode


def escape(text: str) -> str:
    """Sonderzeichen im WLAN-Format maskieren: \\ ; , : "  """
    for ch in ('\\', ';', ',', ':', '"'):
        text = text.replace(ch, '\\' + ch)
    return text


def wlan_string(ssid: str, password: str, encryption: str = "WPA", hidden: bool = False) -> str:
    if encryption == "nopass":
        return f"WIFI:T:nopass;S:{escape(ssid)};H:{str(hidden).lower()};;"
    return (f"WIFI:T:{encryption};S:{escape(ssid)};"
            f"P:{escape(password)};H:{str(hidden).lower()};;")


def main():
    ap = argparse.ArgumentParser(description="WLAN-Zugangsdaten als QR-Code")
    ap.add_argument("-s", "--ssid", help="WLAN-Name")
    ap.add_argument("-p", "--passwort", help="WLAN-Passwort")
    ap.add_argument("-e", "--verschluesselung", default="WPA", choices=["WPA", "WEP"],
                    help="Verschlüsselung (Standard: WPA, gilt auch für WPA2/WPA3)")
    ap.add_argument("--offen", action="store_true", help="WLAN ohne Passwort")
    ap.add_argument("--versteckt", action="store_true", help="WLAN-Name ist versteckt")
    ap.add_argument("-o", "--ausgabe", default="wlan_qr.png", help="Ausgabedatei (PNG)")
    args = ap.parse_args()

    ssid = args.ssid or input("WLAN-Name: ").strip()
    if not ssid:
        sys.exit("Fehler: WLAN-Name fehlt.")

    if args.offen:
        enc, pw = "nopass", ""
    else:
        enc = args.verschluesselung
        pw = args.passwort if args.passwort is not None else getpass.getpass("WLAN-Passwort: ")
        if not pw:
            sys.exit("Fehler: Passwort fehlt (oder --offen verwenden).")

    img = qrcode.make(wlan_string(ssid, pw, enc, args.versteckt), box_size=10, border=4)
    img.save(args.ausgabe)
    print(f"QR-Code gespeichert: {args.ausgabe}")


if __name__ == "__main__":
    main()
