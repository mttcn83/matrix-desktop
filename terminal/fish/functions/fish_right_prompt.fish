function fish_right_prompt
    test $COLUMNS -ge 72; or return
    set -l now (string split : -- (date '+%H:%M'))
    set_color a3a39f
    printf '%s' $now[1]
    set_color ff4235
    printf ':'
    set_color a3a39f
    printf '%s  ' $now[2]
    set_color normal
end
