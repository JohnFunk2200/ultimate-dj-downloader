"""Search songs and albums by name (typed in the bar instead of a link): the Deezer catalog (free, no account),
with iTunes as a fallback. Results carry the real metadata (artist, title, album, track numbers, length, ISRC,
cover), so the songs are then found on Soulseek / YouTube Music like a Spotify list and tagged properly."""

import urllib.parse

from . import net
from .services import Obj, to_float


def _q(s):
    return urllib.parse.quote(s.strip())


def search(query, limit=25):
    """(songs, albums) for a text search. songs: Obj(title, artist, album, dur, cover, isrc?, id);
    albums: Obj(id, title, artist, year, tracks, cover, kind, src)."""
    songs, albums = [], []
    try:
        d = net.get_json(f"https://api.deezer.com/search/track?q={_q(query)}&limit={limit}")
        for r in d.get("data") or []:
            alb = r.get("album") or {}
            songs.append(Obj(title=r.get("title") or "", artist=(r.get("artist") or {}).get("name", ""),
                             album=alb.get("title", ""), dur=to_float(r.get("duration")), cover=alb.get("cover_xl", ""),
                             id=f"dz{r.get('id')}", site="dz"))
        d = net.get_json(f"https://api.deezer.com/search/album?q={_q(query)}&limit={limit}")
        for r in d.get("data") or []:
            albums.append(Obj(id=str(r.get("id")), title=r.get("title") or "", artist=(r.get("artist") or {}).get("name", ""),
                              year="", tracks=int(r.get("nb_tracks") or 0), cover=r.get("cover_xl", ""),
                              kind=(r.get("record_type") or "album"), src="dz"))
    except Exception:  # noqa: BLE001 - Deezer down / blocked: iTunes
        pass
    if songs or albums:
        return songs, albums
    d = net.get_json(f"https://itunes.apple.com/search?term={_q(query)}&entity=song&limit={limit}")
    for r in d.get("results") or []:
        songs.append(Obj(title=r.get("trackName") or "", artist=r.get("artistName") or "", album=r.get("collectionName") or "",
                         dur=to_float(r.get("trackTimeMillis")) / 1000, cover=_itunes_art(r), id=f"it{r.get('trackId')}",
                         site="it"))
    d = net.get_json(f"https://itunes.apple.com/search?term={_q(query)}&entity=album&limit={limit}")
    for r in d.get("results") or []:
        albums.append(Obj(id=str(r.get("collectionId")), title=r.get("collectionName") or "", artist=r.get("artistName") or "",
                          year=(r.get("releaseDate") or "")[:4], tracks=int(r.get("trackCount") or 0),
                          cover=_itunes_art(r), kind="album", src="it"))
    return songs, albums


def _itunes_art(r):
    return (r.get("artworkUrl100") or "").replace("100x100bb", "1200x1200bb")


def album_tracks(album):
    """The album's tracklist as song objects (album, track numbers, lengths, ISRC, cover)."""
    out = []
    if album.src == "it":
        d = net.get_json(f"https://itunes.apple.com/lookup?id={album.id}&entity=song&limit=200")
        rows = [r for r in d.get("results") or [] if r.get("wrapperType") == "track"]
        rows.sort(key=lambda r: (r.get("discNumber") or 1, r.get("trackNumber") or 0))
        for i, r in enumerate(rows, 1):
            out.append(Obj(title=r.get("trackName") or "", artist=r.get("artistName") or album.artist, album=album.title,
                           dur=to_float(r.get("trackTimeMillis")) / 1000, num=i, cover=album.cover, site="it",
                           id=f"it{r.get('trackId')}", in_album=True, folder=album.title))
        return out
    info = net.get_json(f"https://api.deezer.com/album/{album.id}")
    album.year = (info.get("release_date") or "")[:4]
    album.title = info.get("title") or album.title
    album.artist = (info.get("artist") or {}).get("name") or album.artist
    album.cover = info.get("cover_xl") or album.cover
    d = net.get_json(f"https://api.deezer.com/album/{album.id}/tracks?limit=300")
    rows = d.get("data") or []
    rows.sort(key=lambda r: (r.get("disk_number") or 1, r.get("track_position") or 0))
    for i, r in enumerate(rows, 1):
        out.append(Obj(title=r.get("title") or "", artist=(r.get("artist") or {}).get("name") or album.artist,
                       album=album.title, dur=to_float(r.get("duration")), num=i, isrc=r.get("isrc") or "",
                       cover=album.cover, site="dz", id=f"dz{r.get('id')}", in_album=True, folder=album.title))
    return out


def album_by_id(src_id):
    """'dz:123' / 'it:456' (as kept in Recent) -> album object."""
    src, _, aid = src_id.partition(":")
    if src == "it":
        d = net.get_json(f"https://itunes.apple.com/lookup?id={aid}")
        r = (d.get("results") or [{}])[0]
        return Obj(id=aid, title=r.get("collectionName") or "", artist=r.get("artistName") or "", year="",
                   tracks=int(r.get("trackCount") or 0), cover=_itunes_art(r), kind="album", src="it")
    return Obj(id=aid, title="", artist="", year="", tracks=0, cover="", kind="album", src="dz")
