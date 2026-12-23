"""Option tables shown in the combo boxes (label -> value). Order matters (saved settings use the index)."""

from .paths import IS_MAC

VIDEO_QUALITIES = {
    "Best available": 0, "4K  (2160p)": 2160, "1440p  (2K)": 1440, "1080p  (Full HD)": 1080,
    "720p  (HD)": 720, "480p": 480, "360p": 360, "240p": 240, "144p": 144,
}
CONTAINERS = {"MP4  (plays everywhere)": "mp4", "MKV": "mkv", "WEBM": "webm", "Original  (no remux)": ""}
CODECS = {"Prefer H.264  (most compatible)": "h264", "Best quality  (any codec)": "", "VP9": "vp9", "AV1  (smallest files)": "av01"}
AUDIO_FORMATS = {
    "MP3": "mp3", "M4A  (AAC)": "m4a", "OPUS": "opus", "OGG  (Vorbis)": "vorbis",
    "FLAC  (lossless container)": "flac", "WAV  (uncompressed)": "wav", "ALAC  (Apple lossless)": "alac",
    "Original  (no re-encode)": "best",
    "AIFF  (lossless - rekordbox / Apple)": "aiff",
}
AUDIO_EXT = {"mp3": "mp3", "m4a": "m4a", "opus": "opus", "vorbis": "ogg", "flac": "flac", "wav": "wav", "alac": "m4a", "best": "", "aiff": "aiff"}
AUDIO_QUALITIES = {
    "Best  (VBR, ~245 kbps)": "0", "320 kbps": "320K", "256 kbps": "256K", "192 kbps": "192K",
    "128 kbps": "128K", "96 kbps": "96K",
}
LOSSLESS_AUDIO = ("flac", "wav", "alac", "best", "aiff")

BROWSERS = {"None": "", "Firefox": "firefox", "Chrome": "chrome", "Edge": "edge",
            "Brave": "brave", "Opera": "opera", "Vivaldi": "vivaldi"}
if IS_MAC:
    BROWSERS["Safari"] = "safari"

MATCH_SOURCES = {
    "YouTube Music \u2192 YouTube  (fastest)": ["ytm", "yt"],
    "YouTube Music only": ["ytm"],
    "YouTube only": ["yt"],
    "Soulseek \u2192 YouTube Music \u2192 YouTube  (best quality)": ["slsk", "ytm", "yt"],
    "Soulseek only": ["slsk"],
}
SOURCE_NAMES = {"slsk": "Soulseek", "ytm": "YouTube Music", "yt": "YouTube", "isrc": "YouTube Music"}

CV_FORMATS = {
    "MP4  (H.264 + AAC)":          {"ext": "mp4",  "kind": "video", "v": "x264",  "a": "aac", "extra": ["-movflags", "+faststart"]},
    "MKV  (H.264 + AAC)":          {"ext": "mkv",  "kind": "video", "v": "x264",  "a": "aac"},
    "MOV  (H.264 + AAC)":          {"ext": "mov",  "kind": "video", "v": "x264",  "a": "aac", "extra": ["-movflags", "+faststart"]},
    "WEBM  (VP9 + Opus)":          {"ext": "webm", "kind": "video", "v": "vp9",   "a": "opus"},
    "AVI  (MPEG-4 + MP3)":         {"ext": "avi",  "kind": "video", "v": "mpeg4", "a": "mp3"},
    "GIF  (animated, no sound)":   {"ext": "gif",  "kind": "gif"},
    "MP3":                         {"ext": "mp3",  "kind": "audio", "a": "mp3"},
    "M4A  (AAC)":                  {"ext": "m4a",  "kind": "audio", "a": "aac"},
    "OPUS":                        {"ext": "opus", "kind": "audio", "a": "opus"},
    "OGG  (Vorbis)":               {"ext": "ogg",  "kind": "audio", "a": "vorbis"},
    "FLAC  (lossless)":            {"ext": "flac", "kind": "audio", "a": "flac"},
    "WAV  (uncompressed)":         {"ext": "wav",  "kind": "audio", "a": "wav"},
    "ALAC  (Apple lossless .m4a)": {"ext": "m4a",  "kind": "audio", "a": "alac"},
    "AIFF  (lossless - rekordbox / Apple)": {"ext": "aiff", "kind": "audio", "a": "aiff"},
}
CV_QUALITIES = {"High quality": 0, "Balanced": 1, "Small file": 2}
CV_RESOLUTIONS = {"Keep original": 0, "2160p (4K)": 2160, "1440p": 1440, "1080p": 1080,
                  "720p": 720, "480p": 480, "360p": 360, "240p": 240}
CV_BITRATES = {"Best": "", "320 kbps": "320k", "256 kbps": "256k", "192 kbps": "192k",
               "128 kbps": "128k", "96 kbps": "96k"}

MEDIA_FILTER = ("Media files (*.mp4 *.mkv *.webm *.mov *.avi *.flv *.wmv *.m4v *.ts *.gif *.mp3 *.m4a *.aac "
                "*.opus *.ogg *.flac *.wav *.wma *.alac *.aiff);;All files (*)")
