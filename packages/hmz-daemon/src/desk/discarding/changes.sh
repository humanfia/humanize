# What is changed of these paths, as the panel shows it: what git would write otherwise than it is
# counts, as for the ends of its lines, and what was only written anew as it was does not.
changes() {
  g status --porcelain -z --no-renames --untracked-files=no --ignore-submodules=dirty -- "$@"
}
