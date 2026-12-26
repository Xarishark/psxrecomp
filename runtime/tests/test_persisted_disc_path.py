"""Compile the actual persisted/CLI adapters; test relocation without game data."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check_set(root, text, compiler, env, base):
    """Compile main's own [disc] block: the disc of a set that starts, from what
    settings.toml and --disc1..--disc8 say."""
    functions = []
    for head in ('static int roster_index_for_disc(',
                 'static std::filesystem::path resolve_selected_disc('):
        start = text.index(head)
        functions.append(text[start:text.index('\n}\n', start) + 2])
    start = text.index('        if (!disc_override_path && game_discs.size() > 1) {')
    block = text[start:text.index('\n        }\n', start) + 11]
    source = base / 'set.cpp'
    source.write_text('''#include <iostream>
#include "disc_roster.h"
static std::filesystem::path normalize_disc_path_for_launch(const std::filesystem::path& p) { return p; }
''' + '\n'.join(functions) + '''
// set <settings path> <settings index or 0> <disc1> <disc2> <--disc1 or ""> <--disc2 or "">
int main(int, char** argv) {
    struct { bool has_disc_index; } us = {std::stoi(argv[2]) != 0};
    const char* disc_override_path = nullptr;
    std::filesystem::path resolved_disc = argv[1];
    int selected_disc_index = us.has_disc_index ? std::stoi(argv[2]) : 1;
    const std::vector<std::filesystem::path> game_discs = {argv[3], argv[4]};
    const std::vector<std::string> cli_numbered_discs = {argv[5], argv[6]};
''' + block + '''
    std::cout << selected_disc_index << " " << resolved_disc.generic_string();
}
''', encoding='utf-8')
    exe = base / ('set.exe' if os.name == 'nt' else 'set')
    subprocess.run([compiler, '-std=c++17', '-Werror=return-type', '-I'+str(root/'include'),
                    str(source), '-o', str(exe)], check=True, env=env)
    kit, new = ['kit/a.cue', 'kit/b.cue'], ['new/a.cue', 'new/b.cue']
    for what, path, index, roster, given, expected in (
            ('browsed off the list, no --discN', 'my/copy.cue', 0, kit, ['', ''], '1 my/copy.cue'),
            ('browsed off the list, --discN', 'my/copy.cue', 0, new, new, '1 new/a.cue'),
            ('browsed off the list, only --disc2', 'my/copy.cue', 0, [kit[0], new[1]], ['', new[1]],
             '1 my/copy.cue'),
            ('path of disc 2, no --discN', 'kit/b.cue', 0, kit, ['', ''], '2 kit/b.cue'),
            ('old path of disc 2, --discN', 'old/b.cue', 0, new, new, '2 new/b.cue'),
            ('disc 2 saved, --discN', 'my/copy.cue', 2, new, new, '2 new/b.cue')):
        result = subprocess.run([str(exe), path, str(index)] + roster + given, env=env,
                                check=True, capture_output=True, text=True)
        assert result.stdout == expected, (what, result.stdout, expected)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler', default=os.environ.get('CXX', 'c++'))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    text = (root / 'src/main.cpp').read_text(encoding='utf-8')
    adapters = []
    for name in ('normalize_disc_path_for_launch', 'resolve_persisted_disc_path'):
        start = text.index('static std::filesystem::path ' + name + '(')
        adapters.append(text[start:text.index('\n}\n', start) + 2])
    assert 'resolved_disc = resolve_persisted_disc_path(us.disc_path, user_dir_from_argv(argv[0]))' in text
    assert 'cached = resolve_persisted_disc_path(cached, user_dir_from_argv(argv0))' in text
    with tempfile.TemporaryDirectory(prefix='persisted disc spaces ') as tmp:
        base = Path(tmp)
        product, cwd = base / 'moved product', base / 'unrelated cwd'
        (product / 'inputs').mkdir(parents=True)
        (cwd / 'inputs').mkdir(parents=True)
        relative = 'inputs/Resident Evil 2 [Leon] [SLUS-00748].chd'
        (product / relative).write_bytes(b'authored placeholder')
        (cwd / relative).write_bytes(b'wrong cwd decoy')
        source = base / 'probe.cpp'
        source.write_text('''#include <filesystem>
#include <iostream>
#include "host_path.h"
#include "disc_path.h"
''' + '\n'.join(adapters) + '''
int main(int argc, char** argv) {
    const std::filesystem::path path = argv[2];
    const auto resolved = std::string(argv[1]) == "persisted"
        ? resolve_persisted_disc_path(path, argv[3])
        : normalize_disc_path_for_launch(path);
    // libstdc++'s generic_string() collapses a UNC "\\server" root to "/server";
    // print the native spelling with forward slashes so both C++ libraries agree.
    std::string out = resolved.string();
    for (char& c : out) if (c == '\\\\') c = '/';
    std::cout << out;
}
''', encoding='utf-8')
        compiler = shutil.which(args.compiler) or args.compiler
        env = os.environ.copy()
        env['PATH'] = str(Path(compiler).parent) + os.pathsep + env.get('PATH', '')
        exe = base / ('probe.exe' if os.name == 'nt' else 'probe')
        subprocess.run([compiler, '-std=c++17', '-Werror=return-type', '-I'+str(root/'include'),
                        '-I'+str(root.parent/'recompiler/include'), str(source),
                        str(root/'src/disc_path.cpp'), str(root/'src/cue_sheet.cpp'), '-o', str(exe)],
                       check=True, env=env)
        def check(mode, path, expected):
            result = subprocess.run([str(exe), mode, str(path), str(product)], cwd=cwd,
                                    env=env, check=True, capture_output=True, text=True)
            assert result.stdout == expected, (result.stdout, expected)
        check('persisted', relative, (product/relative).as_posix())
        check('persisted', product/relative, (product/relative).as_posix())
        check('persisted', '', '')
        check('persisted', 'inputs/missing.chd', (product/'inputs/missing.chd').as_posix())
        check('cli', relative, (cwd/relative).as_posix())
        if os.name == 'nt':
            check('persisted', r'\\server\share\RE2 [Leon].chd', '//server/share/RE2 [Leon].chd')
        check_set(root, text, compiler, env, base)
        print('persisted disc: relative, absolute, empty, missing, CLI cwd and Windows UNC, and the disc of a set passed')


if __name__ == '__main__':
    main()
