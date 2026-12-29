#!/bin/bash
# Keep the shell entry point. Use Perl's core modules to scan and hash in one pass.
exec perl - "$@" <<'PERL'
use strict;
use warnings;
use Digest::MD5 qw(md5_hex);
use Time::HiRes qw(stat);
$| = 1;

my %sizes = (normal => 128, large => 256, 'x-large' => 512, 'xx-large' => 1024);
my ($mode, $target, $size) = ('', '', 'normal');
sub usage {
    die "Usage: generate-thumbnails-magick.sh [--size SIZE] (--file FILE | --directory DIR)\n";
}
while (@ARGV) {
    my ($flag, $value) = splice @ARGV, 0, 2;
    usage() unless defined $value && length $value;
    if ($flag eq '-s' || $flag eq '--size') {
        $size = $value;
    } elsif (!$mode && ($flag eq '-f' || $flag eq '--file')) {
        ($mode, $target) = ('file', $value);
    } elsif (!$mode && ($flag eq '-d' || $flag eq '--directory')) {
        ($mode, $target) = ('dir', $value);
    } else {
        usage();
    }
}
usage() unless $mode && exists $sizes{$size};
if ($target !~ m{^/} || $target =~ m{//|/\.\.?(?:/|$)}) {
    require File::Spec;
    $target = File::Spec->rel2abs($target);
}
exit 2 unless ($mode eq 'dir' ? -d $target : -f $target);

my $root = $ENV{XDG_CACHE_HOME} || "$ENV{HOME}/.cache";
my $cache = "$root/thumbnails/$size";
unless (-d $cache) {
    require File::Path;
    File::Path::make_path($cache, {mode => 0700});
}
my $geometry = "$sizes{$size}x$sizes{$size}";

# The parent owns temporary files and emits completion lines only after rename.
# Keep ImageMagick single-threaded and limit concurrent cold decodes.
my $limit = 4;
my %jobs;
my ($failed, $cancelled) = (0, 0);

sub stop_workers {
    my ($signal) = @_;
    for my $pid (keys %jobs) {
        kill $signal, -$pid or kill $signal, $pid;
    }
}
sub cancel {
    return if $cancelled;
    $cancelled = 1;
    stop_workers('TERM');
    alarm 1;
}
$SIG{INT} = $SIG{TERM} = $SIG{HUP} = $SIG{PIPE} = \&cancel;
$SIG{ALRM} = sub { stop_workers('KILL') };

sub complete_png {
    my ($path) = @_;
    open my $image, '<:raw', $path or return 0;
    my ($header, $end);
    # Only fetch the two PNG markers, even on a large warm cache.
    return sysread($image, $header, 8) == 8 && $header eq "\x89PNG\r\n\x1a\n"
        && sysseek($image, -12, 2) && sysread($image, $end, 12) == 12
        && $end eq "\0\0\0\0IEND\xaeB\x60\x82";
}

sub finish_one {
    my $pid = wait;
    my $status = $?;
    return if $pid < 0 && $!{EINTR};
    die "Cannot wait for thumbnail worker: $!\n" if $pid < 0;
    my ($temp, $source, $output, $original) = @{delete $jobs{$pid}};
    return if $cancelled;
    my @current = stat($source);
    # A file replaced during decoding must not acquire a fresh stale preview.
    if ($status || !@current || grep { $current[$_] != $original->[$_] } (0, 1, 7, 9, 10)) {
        $failed = 1;
        return;
    }
    my $path = $temp->filename;
    unless (complete_png($path) && rename($path, $output)) {
        $failed = 1;
        return;
    }
    print "FILE $source\n" if $source !~ /[\r\n]/;
}

# Match ThumbnailImage.qml's encodeURIComponent on UTF-8 path components.
sub encode_path {
    my ($encoded) = @_;
    $encoded =~ s{([^a-zA-Z0-9.~_!()*'/-])}{sprintf '%%%02X', ord $1}ge;
    return $encoded;
}

sub generate {
    my ($source, $prefix, $name) = @_;
    my $output = "$cache/" . md5_hex($prefix, encode_path($name)) . '.png';
    my @original = stat($source);
    return unless @original && -f _;
    my @cached = stat($output);
    return if @cached && $cached[7] && $cached[9] >= $original[9] && complete_png($output);

    finish_one() while keys(%jobs) >= $limit && !$cancelled;
    return if $cancelled;
    require File::Temp;
    require POSIX;
    my $temp = File::Temp->new(DIR => $cache, SUFFIX => '.png');
    close $temp or die "Cannot close temporary thumbnail: $!\n";
    my $pid = fork;
    unless (defined $pid) {
        warn "Cannot start thumbnail worker: $!\n";
        $failed = 1;
        return;
    }
    if (!$pid) {
        $SIG{INT} = $SIG{TERM} = $SIG{HUP} = $SIG{PIPE} = 'DEFAULT';
        POSIX::setpgid(0, 0);
        exec('nice', '-n', '10', 'magick', '-limit', 'thread', '1',
             '-limit', 'memory', '96MiB', '-limit', 'map', '192MiB',
             $source . '[0]', '-resize', $geometry, $temp->filename) or POSIX::_exit(127);
    }
    POSIX::setpgid($pid, $pid);
    $jobs{$pid} = [$temp, $source, $output, \@original];
    stop_workers('TERM') if $cancelled;
}

if ($mode eq 'file') {
    generate($target, 'file://', $target) unless $target =~ /\.(?:gif|mp4|webm|mkv|avi|mov)\z/i;
} else {
    opendir(my $folder, $target) or die "Cannot read directory: $!\n";
    $target =~ s{/+\z}{};
    my $prefix = 'file://' . encode_path("$target/");
    while (!$cancelled && defined(my $name = readdir $folder)) {
        next if $name =~ /^\./;
        next unless $name =~ /\.(?:jpe?g|png|webp|avif|bmp|svg|tiff?|heic|jxl)\z/i;
        generate("$target/$name", $prefix, $name);
    }
}
finish_one() while %jobs;
alarm 0;
exit($cancelled ? 1 : $failed);
PERL
