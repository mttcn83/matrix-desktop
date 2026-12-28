function fish_prompt
    set -l result $status
    set -l elapsed $CMD_DURATION
    set -l path (prompt_pwd -d 2 -D 2 | string replace -ra '[[:cntrl:]]' '?')
    set -l max (math "max(8, floor($COLUMNS * 0.45))")
    set path (string shorten --left --max $max -- "$path")
    set_color ff4235
    printf '  ⠿  '
    if set -q SSH_TTY; or test "$USER" = root
        set_color ff8279
        printf '%s@%s  ' "$USER" (prompt_hostname)
    end
    set_color f5f4ef --bold
    printf '%s' "$path"
    set_color normal
    if test $COLUMNS -ge 60
        if set -q VIRTUAL_ENV
            set_color b8d7c2
            printf '  (%s)' (path basename -- "$VIRTUAL_ENV" | string replace -ra '[[:cntrl:]]' '?')
        end
        if command -q git
            set -lx GIT_OPTIONAL_LOCKS 0
            set_color a3a39f
            fish_git_prompt '   %s'
        end
    end
    if test "$elapsed" -ge 1200 2>/dev/null
        set_color a3a39f
        printf '  %ss' (math -s1 "$elapsed / 1000")
    end
    if test $result -ne 0
        set_color ff6157
        printf '  × %s' $result
    end
    set_color ff4235
    printf '  ❯ '
    set_color normal
end
