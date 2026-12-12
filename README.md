# krep

krep searches source trees, large text files and standard input. It matches literal strings by default, supports POSIX extended regular expressions and can emit byte offsets for editors and scripts. Version 4.0 adds automatic recursion, multiple search roots, smart case, file types and parallel search across files.

```sh
krep 'parse_config' src include          # search both trees
krep -S 'timeout' -t py .                # find timeout, Timeout and TIMEOUT
krep --column -E 'error [0-9]+' app.log  # path:line:byte-column:text
krep --files -t c -g '!vendor/*' .      # inspect the candidate paths
git diff | krep -n 'TODO'               # search a pipe
```

## Build and install

Build with GCC or Clang, Make and pthreads on a POSIX system.

```sh
git clone https://github.com/davidesantangelo/krep.git
cd krep
make
./krep --version
make install PREFIX="$HOME/.local"
```

Homebrew users can install the packaged release with `brew install krep`. Use `make PORTABLE=1` for distribution or `make NATIVE=1` to tune for the build machine. Run `make clean` when switching flags.

## Choose the input

```text
krep [OPTIONS] PATTERN [PATH ...]
krep [OPTIONS] (-e PATTERN | -f FILE) ... [PATH ...]
krep --files [OPTIONS] [PATH ...]
krep [OPTIONS] -s PATTERN STRING
```

A path can be a file, a directory or `-` for stdin. With no path, krep searches the working directory in a terminal and reads a pipe or redirected file when one is supplied. Use `-r` to force the working directory in a pipeline. Options can appear before or after the pattern. Use `--` before a pattern or filename beginning with a dash.

Directory searches read nested `.gitignore` files and skip hidden entries, common build directories and generated file extensions. Ignore files support basename globs, directory-only rules, negation and paths relative to the containing ignore file. Matching uses POSIX `fnmatch`; Git's full wildmatch syntax and global ignore configuration are outside this implementation. Symlinks encountered during traversal are skipped. An explicitly named regular file is searched directly.

| Select paths | Effect |
| --- | --- |
| `--files` | List candidate paths without opening their contents. |
| `-t TYPE`, `-T TYPE` | Include or exclude a file type. Repeat to select several. Run `--type-list` for names and globs. |
| `-g GLOB` | Include matching files or exclude with `!GLOB`. The last matching glob wins. Quote globs in the shell. |
| `--exclude GLOB` | Skip matching files or prune directories. |
| `--max-depth N` | Visit entries up to N levels below each root. Use 1 for its immediate files. |
| `--hidden`, `--no-ignore` | Include hidden entries, or disable ignore files and built-in path exclusions. Combine to enable both. |

Recursive content searches normally skip files with a NUL byte in the first KiB. A positive `-g` also searches matching generated extensions and binary data. Thus a candidate from `--files` can be skipped when the content is inspected.

## Search and output

| Task | Options |
| --- | --- |
| Match a literal or a POSIX extended expression | `-F` (default), `-E` |
| Match any of several patterns | Repeat `-e`, or use `-f FILE` for one pattern per line. `-f -` reads patterns from stdin. |
| Select case and word boundaries | `-i` ignores ASCII case. `-S` does so when every pattern lacks an uppercase ASCII letter. `--case-sensitive` restores exact case. `-w` requires word boundaries. |
| Locate a match | `-n` adds line numbers. `--column` adds line numbers and the first matching byte column. Both start at 1. |
| Select text | `-o` prints each match with its line number. `-A N`, `-B N` and `-C N` add context after, before or around matching lines. |
| Count or limit | `-c` counts matching lines. `-co` counts occurrences. `-m N` caps matches per input, or matching lines in line-count mode. |
| Find paths or check existence | `-l` lists files with matches, `-L` files without matches, and `-q` exits on the first hit. `-0` NUL-terminates plain path lists. |
| Control presentation | `-I` hides filenames in text and count output, `-H` shows them. `--color=auto\|always\|never` selects color. `NO_COLOR` disables automatic color. |
| Control execution | `-j N` or `--threads N` sets the worker limit. `0` selects automatically. `--stats` writes search statistics to stderr. |

```sh
krep -l0 -e old_symbol -e deprecated_symbol src | xargs -0 wc -l
krep -I -c 'request_id=' access.log
krep --json -o 'panic' service.log
```

`--json` writes one JSON object per line. Full-line records include the text and match spans. With `-o`, each record describes one match. Byte offsets start at zero and the end is exclusive. Columns start at one and also count bytes. Valid UTF-8 is preserved. Each invalid byte is escaped as its corresponding U+00xx code point, and positions refer to the original bytes.

Exit status is **0** when any input matches, **1** when none match and **2** on error. This match-based status also applies to `-L`. In `--files` mode, status 0 means at least one path was listed. A successful `-q` takes precedence over earlier path errors.

## Upgrading from 3.x and using krep alongside rg

- Directory operands now recurse automatically and honor local ignore rules by default. Use `--no-ignore` to include ignored paths.
- `-j N` is the preferred thread option. Numeric `-t N` still works, while `-t py` selects Python files. Both `-V` and `-v` print the version.
- krep retains literal matching and filename prefixes by default, including for a single named file. Use `-E` for regexes and `-I` for text without the path prefix. krep's JSON Lines schema is specific to krep.
- Parallel directory searches keep each file's output together. Files may finish in a different order between runs. Use `-j 1` to follow traversal order.

## Performance

The literal engine compares pairs of bytes with NEON, SSE2, AVX2 or AVX-512, including for ASCII case-insensitive patterns of 2–64 bytes. It verifies candidate matches and skips stretches without candidates. Directory workers share a compiled query. Text output consumes matches in file order, and JSON escaping writes ordinary text in spans. A quiet search for one nonempty literal on stdin can return before EOF, retaining only enough overlap to catch a match across reads. Whole-word and regex stdin searches buffer their input.

Measured on an 8-core Apple M1 running macOS 27.2.1 (ARM64), with Apple Clang 21, optimized NEON builds and ripgrep 16.0.0. The table gives median wall time in **milliseconds** over nine warm-cache process invocations, including startup. The subtitles corpus contains 962,265,970 bytes. The log and source-tree cases use generated inputs.

| Workload | krep 4.0.0 | krep 3.1.0 | rg 16.0.0 |
| --- | ---: | ---: | ---: |
| Subtitles, count `the`, one worker | 346.38 | 424.38 | 490.99 |
| Subtitles, count `the`, automatic workers | 87.61 | 108.38 | 490.05 |
| Subtitles, count `Sherlock Holmes`, one worker | 109.39 | 137.73 | 133.99 |
| Subtitles, count `SHERLOCK` ignoring case, one worker | 115.85 | 528.44 | 221.20 |
| List files matching either of two literals in 512 files | 10.66 | 24.00 | 11.93 |
| Count `request=[0-9]+` in 12,000 log lines | 10.56 | 10.90 | 5.64 |
| Write 12,000 JSON line records | 12.92 | 49.97 | — |

The ripgrep comparison uses fixed strings for literal cases, ASCII matching, and equivalent filename and count output. The regex row uses each tool's regex engine. Ripgrep was faster in that regex case. Hardware, cache state, match density and output mode all affect the timings. The [raw results](docs/benchmark-4.0.0-macos-arm64.json) include every sample, versions, dataset sizes and the corpus checksum.

### Reproduce

The benchmark generates its own log and 512-file source tree. When `--rg` is present it also checks ripgrep. Each case verifies output bytes and exit status before timing, rotates the order of executables, and records every sample. JSON output is compared across krep versions. The optional `--corpus` adds four searches on a local text file.

```sh
baseline_dir="$(mktemp -d)"
git archive v3.1.0 | tar -x -C "$baseline_dir"
make -C "$baseline_dir" PORTABLE=1
make clean && make PORTABLE=1
python3 test/benchmark_release.py --baseline "$baseline_dir/krep" --rg --runs 9 \
  --corpus subtitles2016-sample.en --json benchmark-results.json
```

Omit `--corpus` to run entirely on the generated dataset. The subtitles corpus is also used by the repository's `make bench-rg` target.

## Tests

```sh
make ci                # C unit tests, guarded buffers, directory and CLI checks
make sanitize          # rebuild and run with AddressSanitizer and UBSan
make clean && make     # restore the optimized binary
```

See the [changelog](CHANGELOG.md) for release notes. krep is written by [Davide Santangelo](https://github.com/davidesantangelo) and distributed under the [BSD 2-Clause License](LICENSE).
