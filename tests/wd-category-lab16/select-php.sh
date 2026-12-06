#!/usr/bin/env bash
# Source this file in bash. No installs, no php.ini edits.
# Only a PHP binary's own extension directory is considered for dynamic loading.
wd_php_check() {
	local bin=$1 backend=$2
	shift 2
	env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 "$bin" "$@" -r '
		if (PHP_SAPI !== "cli" || PHP_VERSION_ID < 80400 || PHP_VERSION_ID >= 80500) exit(1);
		foreach (["mbstring", "intl", "dom", "xml", $argv[1]] as $e) {
			if (!extension_loaded($e)) exit(2);
		}
	' -- "$backend" >/dev/null 2>&1
}
wd_select_php() {
	local driver=$1 path bin extdir
	local -a candidates=("${PHP_BIN:-php}") flags=()
	if [[ -z ${PHP_BIN:-} ]]; then
		candidates+=(php8.4 php84 /usr/bin/php8.4 /usr/local/bin/php8.4 /usr/local/bin/php84 /usr/local/php8.4/bin/php /usr/local/php84/bin/php /opt/alt/php84/usr/bin/php /opt/cpanel/ea-php84/root/usr/bin/php /opt/plesk/php/8.4/bin/php)
	fi
	for path in "${candidates[@]}"; do
		bin=$(command -v "$path" 2>/dev/null) || continue
		[[ -f "$bin" && -x "$bin" ]] || continue
		bin=$(realpath "$bin") || continue
		flags=()
		if wd_php_check "$bin" "$driver"; then
			WD_PHP_REAL=$bin
			WD_PHP_FLAGS=()
			return 0
		fi
		extdir=$(env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 "$bin" -r 'if (PHP_SAPI !== "cli" || PHP_VERSION_ID < 80400 || PHP_VERSION_ID >= 80500) exit(1); echo ini_get("extension_dir");' 2>/dev/null) || continue
		[[ "$extdir" = /* && -f "$extdir/$driver.so" ]] || continue
		# Avoid duplicate module loading and do not load unrelated extensions.
		env -i HOME="$HOME" PATH="$PATH" LANG=C.UTF-8 LC_ALL=C.UTF-8 "$bin" -r 'exit(extension_loaded($argv[1]) ? 0 : 1);' -- "$driver" >/dev/null 2>&1 && continue
		flags=(-d "extension=$extdir/$driver.so")
		if wd_php_check "$bin" "$driver" "${flags[@]}"; then
			WD_PHP_REAL=$bin
			WD_PHP_FLAGS=("${flags[@]}")
			return 0
		fi
	done
	return 1
}
