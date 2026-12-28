function fish_title
    set -l cwd (prompt_pwd -d 1 -D 1 | string replace -ra '[[:cntrl:]]' '?')
    if set -q SSH_TTY
        printf '%s  ·  ' (prompt_hostname)
    end
    set -l title fish
    if set -q argv[1]
        # Show only a command name. Skip arguments and variable assignments.
        set -l command_name (string split -m 1 ' ' -- "$argv[1]")[1]
        if string match -rq '^[[:alnum:]_./+-]+$' -- "$command_name"
            set title "$command_name"
        end
    end
    printf '%s  ·  %s' "$title" "$cwd"
end
