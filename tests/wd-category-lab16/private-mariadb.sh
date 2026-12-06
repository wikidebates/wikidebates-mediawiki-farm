#!/usr/bin/env bash
# Sourced only for an explicitly selected MariaDB laboratory.
wd_maria_preflight() {
	[[ $(id -u) != 0 ]] || { echo 'Private MariaDB lab requires an unprivileged user.' >&2; return 1; }
	WD_MARIA_SERVER=$(command -v mariadbd || command -v mysqld) || return 1
	WD_MARIA_INSTALL=$(command -v mariadb-install-db || command -v mysql_install_db) || return 1
	WD_MARIA_CLIENT=$(command -v mariadb || command -v mysql) || return 1
	WD_MARIA_SERVER=$(realpath "$WD_MARIA_SERVER")
	WD_MARIA_INSTALL=$(realpath "$WD_MARIA_INSTALL")
	WD_MARIA_CLIENT=$(realpath "$WD_MARIA_CLIENT")
	"$WD_MARIA_SERVER" --no-defaults --version | grep -qi mariadb || return 1
}
wd_maria_client() {
	env -i HOME="$LAB/home" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
		"$WD_MARIA_CLIENT" --no-defaults --protocol=SOCKET --socket="$LAB/mysql.sock" --user=root --batch --skip-column-names "$@"
}
wd_maria_cleanup() {
	# Only the child process launched by this script, never a service PID.
	if [[ -n ${WD_MARIA_PID:-} ]]; then
		if jobs -pr | grep -Fxq "$WD_MARIA_PID"; then
			kill -TERM "$WD_MARIA_PID" 2>/dev/null || true
		fi
		wait "$WD_MARIA_PID" 2>/dev/null || true
	fi
}
wd_maria_start() {
	# Fail rather than connect to any pre-existing socket or data directory.
	[[ ${#LAB} -lt 85 && ! -e "$LAB/mysql.sock" && ! -e "$LAB/mariadb-data" ]] || return 1
	mkdir -m 700 "$LAB/mariadb-data" "$LAB/mariadb-tmp" || return 1
	env -i HOME="$LAB/home" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
		"$WD_MARIA_INSTALL" --no-defaults --datadir="$LAB/mariadb-data" \
		--auth-root-authentication-method=normal --skip-test-db \
		> "$LAB/mariadb-install-private.log" 2>&1 || return 1
	# No listening TCP port, replication, service manager, or production options.
	env -i HOME="$LAB/home" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 \
		"$WD_MARIA_SERVER" --no-defaults --datadir="$LAB/mariadb-data" \
		--socket="$LAB/mysql.sock" --pid-file="$LAB/mariadb.pid" --skip-networking \
		--log-error="$LAB/mariadb-private.log" --tmpdir="$LAB/mariadb-tmp" \
		--innodb-buffer-pool-size=64M --max-connections=10 --performance-schema=OFF \
		> "$LAB/mariadb-stdout-private.log" 2>&1 &
	WD_MARIA_PID=$!
	trap wd_maria_cleanup EXIT
	trap 'exit 130' INT
	trap 'exit 143' TERM
	local i identity expected
	expected=$(printf '%s/\t%s/mysql.sock\t1' "$LAB/mariadb-data" "$LAB")
	for ((i=0;i<60;i++)); do
		kill -0 "$WD_MARIA_PID" 2>/dev/null || break
		if [[ -S "$LAB/mysql.sock" && ! -L "$LAB/mysql.sock" ]]; then
			identity=$(wd_maria_client -e 'SELECT @@datadir, @@socket, @@skip_networking' 2>/dev/null) || identity=''
			if [[ "$identity" = "$expected" ]]; then return 0; fi
			if [[ -n "$identity" ]]; then echo 'Unexpected database identity; refusing.' >&2; return 1; fi
		fi
		sleep 1
	done
	return 1
}
wd_maria_seed_database() {
	local lang=$1 pass identity expected
	[[ "$lang" = fr || "$lang" = en ]] || return 1
	pass=$("$PHP_BIN" -r 'echo bin2hex(random_bytes(24));') || return 1
	[[ "$pass" =~ ^[0-9a-f]{48}$ ]] || return 1
	printf '%s\n' "$pass" > "$LAB/$lang/dbpass.txt" || return 1
	# Recheck the child process and the exact database identity before any SQL writes.
	[[ -S "$LAB/mysql.sock" && ! -L "$LAB/mysql.sock" ]] || return 1
	jobs -pr | grep -Fxq "$WD_MARIA_PID" || return 1
	expected=$(printf '%s/\t%s/mysql.sock\t1' "$LAB/mariadb-data" "$LAB")
	identity=$(wd_maria_client -e 'SELECT @@datadir, @@socket, @@skip_networking') || return 1
	[[ "$identity" = "$expected" ]] || return 1
	printf "CREATE DATABASE wd_pf_lab_%s CHARACTER SET utf8mb4;\nCREATE USER 'wd_pf_lab_%s'@'localhost' IDENTIFIED BY '%s';\nGRANT ALL PRIVILEGES ON wd_pf_lab_%s.* TO 'wd_pf_lab_%s'@'localhost';\n" \
		"$lang" "$lang" "$pass" "$lang" "$lang" | wd_maria_client || return 1
}
