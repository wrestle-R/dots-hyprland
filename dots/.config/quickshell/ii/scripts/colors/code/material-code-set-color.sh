#!/usr/bin/env bash
COLOR_FILE_PATH="${XDG_STATE_HOME:-$HOME/.local/state}/quickshell/user/generated/color.txt"

# Define an array of possible VSCode settings file paths for various forks
settings_paths=(
    "${XDG_CONFIG_HOME:-$HOME/.config}/Code/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/VSCodium/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/Code - OSS/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/Code - Insiders/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/Cursor/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/Antigravity/User/settings.json"
    "${XDG_CONFIG_HOME:-$HOME/.config}/Windsurf/User/settings.json"

    # Add more paths as needed for other forks
)

existing_paths=()
for CODE_SETTINGS_PATH in "${settings_paths[@]}"; do
    if [[ -f "$CODE_SETTINGS_PATH" ]]; then
        existing_paths+=("$CODE_SETTINGS_PATH")
    fi
done

((${#existing_paths[@]} > 0)) || exit 0

if [[ ! -r "$COLOR_FILE_PATH" ]]; then
    echo "material-code-set-color: unreadable color file: $COLOR_FILE_PATH" >&2
    exit 1
fi

exec perl - "$COLOR_FILE_PATH" "${existing_paths[@]}" <<'PERL'
use strict;
use warnings;

my $KEY = 'material-code.primaryColor';
my $COLOR_RE = qr/\A#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\z/;
my %ESC = ('"' => '"', '\\' => '\\', '/' => '/', b => "\b", f => "\f", n => "\n", r => "\r", t => "\t");

sub line_start {
    my ($text, $idx) = @_;
    return 0 if $idx <= 0;
    my $n = rindex($text, "\n", $idx - 1);
    my $r = rindex($text, "\r", $idx - 1);
    return ($n > $r ? $n : $r) + 1;
}

sub decode_json_str {
    my ($raw) = @_;
    my $inner = substr($raw, 1, length($raw) - 2);
    return $inner if index($inner, '\\') < 0;
    my $out = '';
    my $len = length($inner);
    pos($inner) = 0;
    while (pos($inner) < $len) {
        if ($inner =~ /\G([^\\]+)/gc) {
            $out .= $1;
        } elsif ($inner =~ /\G\\(["\\\/bfnrt])/gc) {
            $out .= $ESC{$1};
        } elsif ($inner =~ /\G\\u([0-9a-fA-F]{4})/gc) {
            my $cp = hex($1);
            if ($cp >= 0xD800 && $cp <= 0xDBFF) {
                die "invalid surrogate escape\n" unless $inner =~ /\G\\u([0-9a-fA-F]{4})/gc;
                my $lo = hex($1);
                die "invalid surrogate escape\n" unless $lo >= 0xDC00 && $lo <= 0xDFFF;
                $cp = 0x10000 + (($cp - 0xD800) << 10) + ($lo - 0xDC00);
            } elsif ($cp >= 0xDC00 && $cp <= 0xDFFF) {
                die "invalid surrogate escape\n";
            }
            $out .= chr($cp);
        } else {
            die "invalid string escape\n";
        }
    }
    return $out;
}

sub parse_root_object {
    my ($text) = @_;
    my $len = length($text);
    my @stack;
    my (@members, @matches, $pending, $open_idx, $close_idx);

    my $close_frame = sub {
        my ($start, $end) = @_;
        pop @stack;
        if (!@stack) {
            $close_idx = $start;
            return;
        }
        if (@stack == 1) {
            my $m = [@$pending, $end, undef];
            push @members, $m;
            push @matches, $m if $m->[0] eq $KEY;
        }
        $stack[-1][1] = 'comma_or_end';
    };

    pos($text) = 0;
    while ($text =~ /\G(?:([ \t\r\n]+|\/\/[^\r\n]*|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\\x00-\x1f])*")|([\{\}\[\]:,])|(-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)|(true|false|null))/gc) {
        next if defined $1;
        my $end = pos($text);
        my ($start, $tk, $raw_str);
        if (defined $2) {
            $tk = 'str';
            $raw_str = $2;
            $start = $end - length($raw_str);
        } elsif (defined $3) {
            $tk = $3;
            $start = $end - 1;
        } elsif (defined $4) {
            $tk = 'num';
            $start = $end - length($4);
        } else {
            $tk = 'kw';
            $start = $end - length($5);
        }
        decode_json_str($raw_str) if defined $raw_str && index($raw_str, '\\') >= 0;

        if (!defined $open_idx) {
            die "root value is not an object\n" unless $tk eq '{';
            $open_idx = $start;
            @stack = (['obj', 'key_or_end']);
            next;
        }
        die "trailing content after root object\n" unless @stack;
        my $frame = $stack[-1];
        my ($ctype, $state) = @$frame;

        if ($ctype eq 'obj') {
            if ($state eq 'key_or_end') {
                if ($tk eq '}') {
                    $close_frame->($start, $end);
                } elsif ($tk eq 'str') {
                    if (@stack == 1) {
                        $pending = [decode_json_str($raw_str), $start, undef, undef];
                    }
                    $frame->[1] = 'colon';
                } else {
                    die "expected object key or '}' at offset $start\n";
                }
            } elsif ($state eq 'colon') {
                die "expected ':' at offset $start\n" unless $tk eq ':';
                $frame->[1] = 'val';
            } elsif ($state eq 'val') {
                if ($tk eq '{' || $tk eq '[') {
                    if (@stack == 1) {
                        $pending->[2] = $tk eq '{' ? 'obj' : 'arr';
                        $pending->[3] = $start;
                    }
                    push @stack, $tk eq '{' ? ['obj', 'key_or_end'] : ['arr', 'val_or_end'];
                } elsif ($tk eq 'str' || $tk eq 'num' || $tk eq 'kw') {
                    if (@stack == 1) {
                        my $m = [$pending->[0], $pending->[1], $tk, $start, $end, undef];
                        push @members, $m;
                        push @matches, $m if $m->[0] eq $KEY;
                    }
                    $frame->[1] = 'comma_or_end';
                } else {
                    die "expected value at offset $start\n";
                }
            } else { # comma_or_end
                if ($tk eq ',') {
                    $members[-1][5] = $start if @stack == 1;
                    $frame->[1] = 'key_or_end';
                } elsif ($tk eq '}') {
                    $close_frame->($start, $end);
                } else {
                    die "expected ',' or '}' at offset $start\n";
                }
            }
        } else { # arr
            if ($state eq 'val_or_end') {
                if ($tk eq ']') {
                    $close_frame->($start, $end);
                } elsif ($tk eq '{' || $tk eq '[') {
                    push @stack, $tk eq '{' ? ['obj', 'key_or_end'] : ['arr', 'val_or_end'];
                } elsif ($tk eq 'str' || $tk eq 'num' || $tk eq 'kw') {
                    $frame->[1] = 'comma_or_end';
                } else {
                    die "expected array element or ']' at offset $start\n";
                }
            } else { # comma_or_end
                if ($tk eq ',') {
                    $frame->[1] = 'val_or_end';
                } elsif ($tk eq ']') {
                    $close_frame->($start, $end);
                } else {
                    die "expected ',' or ']' at offset $start\n";
                }
            }
        }
    }

    my $at = pos($text) // 0;
    die "invalid JSONC token at offset $at\n" if $at != $len;
    die "empty document\n" unless defined $open_idx;
    die "unclosed container\n" if @stack || !defined $close_idx;
    die "duplicate top-level key: $KEY\n" if @matches > 1;
    return ($open_idx, $close_idx, \@members, \@matches);
}

sub update_text {
    my ($text, $new_color) = @_;
    my ($open_idx, $close_idx, $members, $matches) = parse_root_object($text);

    if (@$matches) {
        my (undef, undef, $vkind, $vstart, $vend) = @{$matches->[0]};
        die "existing $KEY value is not a string\n" unless $vkind eq 'str';
        my $cur = decode_json_str(substr($text, $vstart, $vend - $vstart));
        return undef if $cur eq $new_color;
        return substr($text, 0, $vstart) . qq("$new_color") . substr($text, $vend);
    }

    my $nl = index($text, "\r\n") >= 0 ? "\r\n" : "\n";
    my $open_ls = line_start($text, $open_idx);
    my $open_prefix = substr($text, $open_ls, $open_idx - $open_ls);
    my $open_indent = $open_prefix =~ /\A[ \t]*\z/ ? $open_prefix : '';

    my $close_ls = line_start($text, $close_idx);
    my $before_close = substr($text, $close_ls, $close_idx - $close_ls);

    if (!@$members) {
        my $indent = "$open_indent  ";
        my $entry = qq($indent"$KEY": "$new_color"$nl);
        my $inner = substr($text, $open_idx + 1, $close_idx - $open_idx - 1);
        if ($inner =~ /\A[ \t]*\z/) {
            return substr($text, 0, $open_idx + 1) . $nl . $entry . $open_indent . substr($text, $close_idx);
        }
        if ($before_close =~ /\A[ \t]*\z/) {
            return substr($text, 0, $close_ls) . $entry . substr($text, $close_ls);
        }
        return substr($text, 0, $close_idx) . $nl . $entry . $open_indent . substr($text, $close_idx);
    }

    my (undef, $key_start, undef, undef, $val_end, $comma_idx) = @{$members->[-1]};
    my $had_trailing_comma = defined $comma_idx;
    my $suffix = $had_trailing_comma ? ',' : '';
    my $key_ls = line_start($text, $key_start);
    my $key_prefix = substr($text, $key_ls, $key_start - $key_ls);
    my $indent = ($key_prefix ne '' && $key_prefix =~ /\A[ \t]*\z/) ? $key_prefix : "$open_indent  ";

    my ($insertion, $insert_pos);
    if ($before_close =~ /\A[ \t]*\z/) {
        $insertion = qq($indent"$KEY": "$new_color"$suffix$nl);
        $insert_pos = $close_ls;
    } elsif (index(substr($text, $open_idx, $close_idx - $open_idx), "\n") < 0
        && index(substr($text, $open_idx, $close_idx - $open_idx), "\r") < 0) {
        my $prev_ch = substr($text, $close_idx - 1, 1);
        $insertion = ($prev_ch eq ' ' || $prev_ch eq "\t")
            ? qq("$KEY": "$new_color"$suffix )
            : qq( "$KEY": "$new_color"$suffix);
        $insert_pos = $close_idx;
    } else {
        $insertion = qq($nl$indent"$KEY": "$new_color"$suffix$nl$open_indent);
        $insert_pos = $close_idx;
    }

    return substr($text, 0, $insert_pos) . $insertion . substr($text, $insert_pos)
        if $had_trailing_comma;
    return substr($text, 0, $val_end) . ',' . substr($text, $val_end, $insert_pos - $val_end)
        . $insertion . substr($text, $insert_pos);
}

sub atomic_write {
    my ($target, $data, $mode, $original) = @_;
    die "file is not writable\n" unless -w $target;
    require Fcntl;
    require IO::Handle;

    my $slash = rindex($target, '/');
    my $dir = $slash < 0 ? '.' : ($slash == 0 ? '/' : substr($target, 0, $slash));
    my ($fh, $tmp);
    for my $n (0 .. 99) {
        my $cand = "$dir/.material-code-$$-$n";
        if (sysopen($fh, $cand, Fcntl::O_WRONLY() | Fcntl::O_CREAT() | Fcntl::O_EXCL(), $mode)) {
            $tmp = $cand;
            last;
        }
    }
    die "cannot create temp file: $!\n" unless defined $tmp;

    my $ok = eval {
        chmod($mode, $fh) or die "chmod failed: $!\n";
        binmode($fh);
        print {$fh} $data or die "write failed: $!\n";
        IO::Handle::flush($fh) or die "flush failed: $!\n";
        IO::Handle::sync($fh) or die "fsync failed: $!\n";
        close($fh) or die "close failed: $!\n";
        $fh = undef;
        # An editor may autosave while we prepare the new settings.
        open(my $current, '<:raw', $target) or die "settings unavailable: $!\n";
        local $/;
        my $latest = <$current>;
        close($current);
        die "settings changed during update\n" unless defined $latest && $latest eq $original;
        rename($tmp, $target) or die "rename failed: $!\n";
        $tmp = undef;
        1;
    };
    my $err = $@;
    close($fh) if defined $fh;
    unlink($tmp) if defined $tmp;
    die $err unless $ok;
}

sub process_file {
    my ($path, $new_color) = @_;
    my $target = $path;
    if (-l $path) {
        require Cwd;
        $target = Cwd::realpath($path);
        die "cannot resolve symlink\n" unless defined $target;
    }
    my @st = stat($target) or die "cannot stat: $!\n";
    die "not a regular file\n" unless -f _;

    open(my $in, '<:raw', $target) or die "cannot read: $!\n";
    local $/;
    my $raw = <$in>;
    close($in);
    $raw = '' unless defined $raw;

    my $chk = $raw;
    die "invalid UTF-8\n" unless utf8::decode($chk);

    my $bom = substr($raw, 0, 3) eq "\xEF\xBB\xBF" ? "\xEF\xBB\xBF" : '';
    my $text = $bom ne '' ? substr($raw, 3) : $raw;
    my $updated = update_text($text, $new_color);
    return unless defined $updated;

    atomic_write($target, $bom . $updated, $st[2] & 0777, $raw);
}

my $color_path = shift @ARGV;
my $new_color = eval {
    open(my $cf, '<:raw', $color_path) or die "$!\n";
    local $/;
    my $raw = <$cf>;
    close($cf);
    $raw = '' unless defined $raw;
    my $chk = $raw;
    die "invalid UTF-8\n" unless utf8::decode($chk);
    $raw =~ s/\A\s+|\s+\z//g;
    $raw;
};
if ($@) {
    my $msg = $@; chomp $msg;
    warn "material-code-set-color: cannot read color file: $msg\n";
    exit 1;
}
if ($new_color !~ $COLOR_RE) {
    warn "material-code-set-color: invalid color value\n";
    exit 1;
}

my $exit_code = 0;
for my $path (@ARGV) {
    eval { process_file($path, $new_color); 1 } or do {
        my $msg = $@; chomp $msg;
        warn "material-code-set-color: skipped $path: $msg\n";
        $exit_code = 1;
    };
}
exit $exit_code;
PERL
