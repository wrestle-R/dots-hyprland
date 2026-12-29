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

sub generate {
    my ($source) = @_;
    return 1 if $source =~ /\.(?:gif|mp4|webm|mkv|avi|mov)\z/i;
    # Match ThumbnailImage.qml's encodeURIComponent on each UTF-8 path component.
    my $encoded = $source;
    $encoded =~ s{([^a-zA-Z0-9.~_!()*'/-])}{sprintf '%%%02X', ord $1}ge;
    my $output = "$cache/" . md5_hex("file://$encoded") . '.png';
    if (-s $output && (stat($output))[9] >= (stat($source))[9]) {
        # Check both ends so an interrupted write does not poison the cache.
        if (open my $image, '<:raw', $output) {
            my ($header, $end);
            return 1 if read($image, $header, 8) == 8 && $header eq "\x89PNG\r\n\x1a\n"
                && seek($image, -12, 2) && read($image, $end, 12) == 12
                && $end eq "\0\0\0\0IEND\xaeB\x60\x82";
        }
    }

    require File::Temp;
    my $temp = File::Temp->new(DIR => $cache, SUFFIX => '.png');
    close $temp or die "Cannot close temporary thumbnail: $!\n";
    my $path = $temp->filename;
    return 0 if system('nice', '-n', '10', 'magick', '-limit', 'thread', '1',
        '-limit', 'memory', '96MiB', '-limit', 'map', '192MiB',
        $source . '[0]', '-resize', $geometry, $path);
    return 0 unless -s $path && rename($path, $output);
    print "FILE $source\n" if $source !~ /[\r\n]/;
    return 1;
}

exit(generate($target) ? 0 : 1) if $mode eq 'file';
opendir(my $folder, $target) or die "Cannot read directory: $!\n";
my $failed = 0;
$target =~ s{/+\z}{};
while (defined(my $name = readdir $folder)) {
    next if $name =~ /^\./;
    my $source = "$target/$name";
    next unless $name =~ /\.(?:jpe?g|png|webp|avif|bmp|svg|tiff?|heic|jxl)\z/i && -f $source;
    $failed = 1 unless generate($source);
}
exit $failed;
PERL
