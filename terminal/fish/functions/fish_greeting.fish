function fish_greeting
    isatty stdout; and isatty stdin; or return 0
    test "$TERM" != dumb; or return 0
    set -q MATRIX_QUIET; and return 0
    # Keep this guard in the current shell. Each new terminal gets its own koi.
    set -q __matrix_koi_shown; and return 0
    if test -x "$HOME/.local/bin/picofetch"
        "$HOME/.local/bin/picofetch" --welcome
        and set -gu __matrix_koi_shown 1
    end
end
