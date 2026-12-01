#!/usr/bin/python3
"""Isolated GTK X11 clipboard owner. Private bounded IPC, never logs contents."""
import os
import struct
import sys
import gi

gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

LIMIT = 50 * 1024 * 1024  # clipboard_blob_store::kMaxBlobBytes
os.environ['GDK_BACKEND'] = 'x11'
ok, _ = Gtk.init_check([])
if not ok:
    sys.exit(1)
clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
ATOM_TARGETS = Gdk.Atom.intern('TARGETS', False)
ATOM_URI_LIST = Gdk.Atom.intern('text/uri-list', False)
ATOM_GNOME_FILES = Gdk.Atom.intern('x-special/gnome-copied-files', False)
ATOM_UTF8 = Gdk.Atom.intern('UTF8_STRING', False)
incoming = bytearray()
outgoing = bytearray()
write_watch = None
generation = 0
owned = False
last_sent = None
os.set_blocking(0, False)
os.set_blocking(1, False)


def drain(_fd, condition):
    global write_watch
    if condition & (GLib.IO_HUP | GLib.IO_ERR):
        Gtk.main_quit()
        return False
    try:
        n = os.write(1, outgoing)
        del outgoing[:n]
    except BlockingIOError:
        pass
    if not outgoing:
        write_watch = None
        return False
    return True


def emit(kind, data):
    global write_watch, last_sent
    if not data or len(data) > LIMIT or last_sent == (kind, data):
        return
    last_sent = (kind, data)
    # If the parent stops reading, bound memory and stop rather than blocking GTK.
    if len(outgoing) + len(data) + 5 > LIMIT + 5:
        # 背压超限：丢弃这一次 clip，而不是把整个 helper 退出。
        # （原先是 Gtk.main_quit()，一次拥塞会让剪贴板同步彻底停摆到下次重启。）
        return
    outgoing.extend(kind + struct.pack('!I', len(data)) + data)
    if write_watch is None:
        write_watch = GLib.io_add_watch(1, GLib.IO_OUT | GLib.IO_HUP | GLib.IO_ERR, drain)


# GTK3 的 Gtk.Clipboard 没有 set_uris()；要同时给出 text/uri-list 与
# x-special/gnome-copied-files（首行 copy/cut），必须走 set_with_data 的惰性回调。
ATOM_TARGETS = None
ATOM_URI_LIST = None
ATOM_GNOME_FILES = None
ATOM_UTF8 = None
pending_uris = []


def _uri_get(clipboard, selection, target_data, index):
    atom = target_data.get_target()
    name = atom.name() if atom is not None else ''
    uris = pending_uris
    if name == 'x-special/gnome-copied-files':
        body = 'copy\n' + '\n'.join(uris)
    elif name in ('text/uri-list', 'UTF8_STRING', 'STRING'):
        body = '\n'.join(uris)
    else:
        return
    target_data.set(ATOM_UTF8 if name in ('UTF8_STRING', 'STRING') else atom, 8,
                    body.encode('utf-8'))


def _uri_clear(clipboard, items):
    pending_uris.clear()


def set_clip_uris(uris):
    """把文件放进剪贴板。

    注意：本机的 PyGObject/GTK3（三台主机实测一致）**既没有 set_uris 也没有
    set_with_data**，所以这里按可用性依次尝试，全部不可用时安全降级——
    丢弃这一次入站文件并记一条日志，而不是抛异常拖垮 helper。
    """
    global pending_uris
    pending_uris = list(uris)
    if hasattr(clipboard, 'set_uris'):          # GTK4 / 较新绑定
        clipboard.set_uris(uris)
        return True
    if hasattr(clipboard, 'set_with_data'):     # 需要 SelectionData 可构造的绑定
        targets = [(ATOM_TARGETS, 0), (ATOM_URI_LIST, 0),
                   (ATOM_GNOME_FILES, 0), (ATOM_UTF8, 0)]
        clipboard.set_with_data(targets, _uri_get, _uri_clear)
        return True
    sys.stderr.write('ClipboardSync: no GTK API to set file uris; dropped\n')
    return False


def changed(_clipboard, event):
    global generation, owned
    generation += 1
    current = generation
    # GTK's selection window is the owner when it serves our latest write.
    owner = Gdk.selection_owner_get(Gdk.SELECTION_CLIPBOARD)
    if owner is not None and owner.get_user_data():
        owned = True
        return
    owned = False

    def text_received(_cb, text, _data):
        if current == generation and not owned and text and '\0' not in text:
            emit(b'T', text.encode('utf-8'))

    def png_received(_cb, selection, _data):
        if current != generation or owned:
            return
        data = selection.get_data()
        if data and bytes(data).startswith(b'\x89PNG\r\n\x1a\n'):
            emit(b'P', bytes(data))

    def uris_received(_cb, uris, _data):
        if current != generation or owned:
            return
        lines = [u for u in (uris or []) if u and u.startswith('file://')]
        if lines:
            # 文件型剪贴板：只发 U。GTK 同时也会把路径当纯文字暴露出来，
            # 若照发会让对端收到一份没有意义的"路径文字"。
            emit(b'U', '\n'.join(lines).encode('utf-8'))
            return
        clipboard.request_text(text_received, None)

    clipboard.request_contents(Gdk.Atom.intern('image/png', False), png_received, None)
    clipboard.request_uris(uris_received, None)


def receive(_fd, condition):
    global owned, generation, last_sent
    try:
        chunk = os.read(0, 65536)
    except BlockingIOError:
        return True
    if not chunk:
        Gtk.main_quit()
        return False
    incoming.extend(chunk)
    while len(incoming) >= 5:
        kind = incoming[:1]
        size = struct.unpack('!I', incoming[1:5])[0]
        if size > LIMIT or kind not in (b'T', b'P', b'U'):
            Gtk.main_quit()
            return False
        if len(incoming) < size + 5:
            break
        data = bytes(incoming[5:5 + size])
        del incoming[:5 + size]
        generation += 1
        owned = True
        last_sent = (bytes(kind), data)
        try:
            if kind == b'U':
                uris = [u for u in data.decode('utf-8').split('\n') if u.startswith('file://')]
                if uris:
                    set_clip_uris(uris)
            elif kind == b'T':
                text = data.decode('utf-8')
                if not text or '\0' in text:
                    continue
                clipboard.set_text(text, -1)
            else:
                if not data.startswith(b'\x89PNG\r\n\x1a\n'):
                    continue
                loader = GdkPixbuf.PixbufLoader.new_with_type('png')
                too_large = []

                def size_prepared(decoder, width, height):
                    if width <= 0 or height <= 0 or width * height > 32 * 1024 * 1024:
                        too_large.append(True)
                        decoder.set_size(1, 1)

                loader.connect('size-prepared', size_prepared)
                loader.write(data)
                loader.close()
                image = loader.get_pixbuf()
                if image is not None and not too_large:
                    clipboard.set_image(image)
        except (UnicodeError, GLib.Error):
            continue
    return True


clipboard.connect('owner-change', changed)
Gdk.Display.get_default().request_selection_notification(Gdk.SELECTION_CLIPBOARD)
GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, receive)
os.write(1, b'R\0\0\0\0')
Gtk.main()
