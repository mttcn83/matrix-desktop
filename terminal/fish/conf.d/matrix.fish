# Matrix · interactive preferences, without universal variables.
status is-interactive; or return
set -gx SHELL (status fish-path)
if not contains -- "$HOME/.local/bin" $PATH
    set -gx PATH "$HOME/.local/bin" $PATH
end
set -g fish_color_normal f5f4ef
set -g fish_color_command f5f4ef --bold
set -g fish_color_param d7d6d1
set -g fish_color_keyword ff8279
set -g fish_color_quote b8d7c2
set -g fish_color_operator ff7167
set -g fish_color_redirection ff7167
set -g fish_color_option c7cee0
set -g fish_color_end ff6157
set -g fish_color_error ff6157 --underline
set -g fish_color_autosuggestion 848482
set -g fish_color_comment 93938f
set -g fish_color_search_match --background=333333
set -g fish_color_selection --background=393939
set -g fish_color_valid_path --underline
set -g fish_color_escape e8be96
set -g fish_pager_color_prefix ff8279 --bold
set -g fish_pager_color_description a6a6a2
set -g fish_pager_color_completion f5f4ef
set -g fish_pager_color_selected_background --background=303030
set -g fish_pager_color_progress ff8279
set -g __fish_git_prompt_showdirtystate 1
set -g __fish_git_prompt_char_dirtystate '•'
set -g __fish_git_prompt_char_stagedstate '+'
set -g __fish_git_prompt_char_invalidstate '!'
set -g __fish_git_prompt_color_branch bbbab6
set -g __fish_git_prompt_color_dirtystate ff6157
set -g __fish_git_prompt_color_stagedstate b8d7c2
