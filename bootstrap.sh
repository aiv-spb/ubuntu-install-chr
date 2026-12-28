#!/usr/bin/env bash
# Интерактивный тестовый установщик: подготовка Ubuntu и запись только после подтверждения.
set -Eeuo pipefail
for tool in apt-get; do
  command -v "$tool" >/dev/null || { echo "Не найдена утилита: $tool" >&2; exit 1; }
done
[[ -n ${SSH_CONNECTION:-${SSH_CLIENT:-}} ]] || { echo 'Запусти из SSH-сеанса.' >&2; exit 1; }
as_root() {
  if (( EUID == 0 )); then "$@"; else sudo -E "$@"; fi
}
if (( EUID != 0 )); then
  command -v sudo >/dev/null || { echo 'Не найдена утилита sudo' >&2; exit 1; }
fi
as_root apt-get update
as_root apt-get install -y git python3 iproute2 util-linux busybox-static file
target="$HOME/ubuntu-install-chr-v0.1.5-test"
[[ ! -e $target ]] || { echo "Каталог уже существует, не перезаписываю: $target" >&2; exit 1; }
git clone --depth 1 --branch v0.1.5-test https://github.com/aiv-spb/ubuntu-install-chr.git "$target"
cd "$target"
echo 'Установка CHR только на временной BIOS VM. Выбранный диск будет ПОЛНОСТЬЮ СТЁРТ.'
lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS
printf 'Системный диск Ubuntu целиком (например /dev/vda): ' >/dev/tty
IFS= read -r disk </dev/tty
printf 'Версия официального CHR MikroTik (например 7.16.1): ' >/dev/tty
IFS= read -r version </dev/tty
[[ -n $disk && -n $version ]] || { echo 'Диск и версия обязательны' >&2; exit 1; }
as_root ./install-chr.sh --version "$version" --disk "$disk" </dev/tty
printf 'Проверка пройдена. Продолжить к ПОЛНОМУ СТИРАНИЮ ДИСКА? Введи YES: ' >/dev/tty
IFS= read -r answer </dev/tty
[[ $answer == YES ]] || { echo 'Остановлено без записи диска.'; exit 0; }
as_root ./install-chr.sh --version "$version" --disk "$disk" --write </dev/tty
