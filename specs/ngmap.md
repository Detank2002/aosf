# NGMap

The map sent as an *ngmap* in place of a zlib-compressed VXL: the same
terrain in about two thirds of the bytes.

| ------------: | ------------ |
| Extension ID: | `0xC3` (195) |
| Version:      | 1            |
| Type:         | `PACKETLESS` |

Written in the style of [aosprotocol](../protocol/extensions/extension.md)'s
extensions; not registered there (yet). `0xC3` is clear of every id
registered in aosprotocol as of 25 December 2026.

## Why

The map is most of what a joining player waits for. In 0.75 it is a `.vxl` in
one zlib stream. zlib sees bytes: it does not know a column from a colour,
and finds repeats only within 32 KiB. An ngmap keeps geometry and colours
apart, predicts each from its neighbours, and compresses the result with
zstd, which finds repeats across the whole map.

| Map (512x512x64) | VXL | zlib VXL (level 6) | ngmap | ngmap / zlib |
|---|---:|---:|---:|---:|
| Titanic Arena | 2,846,332 | 840,246 | 618,715 | 74% |
| Busan Port | 2,960,196 | 479,406 | 309,886 | 65% |
| babelstairs | 2,465,872 | 77,494 | 16,912 | 22% |
| 98 maps drawn at random from [ngspades/maps](https://github.com/ngspades/maps) | 346,071,604 | 45,217,860 | 28,527,430 | 63% |

## What it changes

To a client that took the extension, the data of the
[Map Chunks](../protocol/protocol075.md#map-chunk) after a
[Map Start](../protocol/protocol075.md#map-start-075), put together, is
**either** the zlib stream of every 0.75 server **or** an ngmap. There is no
new packet, and nothing else about the transfer changes. The server chooses
for each map and each client; it never has to send an ngmap.

The first four bytes of the data tell which:

| First bytes   | The data is                                             |
|---------------|---------------------------------------------------------|
| `28 B5 2F FD` | an ngmap, version 2 (this is zstd's frame magic number) |
| `78 ..`       | a zlib stream of VXL, as without the extension          |

An ngmap of version 1 is itself a zlib stream, so it cannot be told from a VXL
this way: a server must not send one. `ngmap_repack` turns one into version 2
without loss.

### When

A client's [ExtInfo](../protocol/extensions/extension.md#extinfo-packet)
usually arrives after the server started its first map. A server sends an
ngmap only to a client whose ExtInfo it has read, so in practice **from the
next map change on**; the first map of the connection is a zlib VXL. The
extension holds for the whole connection, over every Map Start.

## The data

One zstd frame, with its content checksum. Decompressed, little-endian:

| Field Name           | Field Type | Example      | Notes |
|----------------------|------------|--------------|-------|
| Signature            | LE UInt    | `0x1145148A` | Always this. |
| Width, height, depth | LE UShort, three times | `512, 512, 64` | In 0.75, always these. |
| Quality              | UByte      | `100`        | `1`-`100`: how close the colours are. Geometry is exact at any. |
| Geometry             |            |              | One entry for each column. |
| Colours              |            |              | A JPEG of colour tiles behind its length, then one block for each 8x8x8 cell that has a colour to give. |

The geometry and colour coding have details that must match bit for bit. Use
or port the codec rather than write one from this page: it is C++ behind a C
API, under the MIT licence, in
[ngspades/server, `common/ngmap`](https://github.com/ngspades/server/tree/main/common/ngmap),
and a client needs only its decoder (`NGMAP_NO_ENCODER`).

### Colours

At quality 100 a colour is at most one step (of 255) from the VXL's in each
channel. A server should send quality 100. The colours a client holds may then
differ by that step from the server's, which nothing in 0.75 compares.

## Sending it

* The ngmap must be the map the server has **at that Map Start**. A client
  given another plays on terrain that is not there. A server that sends one
  prepared in advance sends the zlib VXL instead once the map was edited.
* What changes in the map while it is sent reaches the client as it does
  without the extension.
* Map Start's size, for 0.75 an estimate, can be the ngmap's true size.

## Receiving it

* A client that takes the extension must still load the zlib VXL.
* It collects the chunks until the server's
  [State Data](../protocol/protocol075.md#state-data), as for a VXL, and
  should set a limit on what it collects and on what it decompresses.
* It refuses an ngmap that is damaged or cut short, or that is not
  512x512x64, as it refuses a bad zlib stream.

## Implementations

* Client: offered to ZeroSpades
  ([#26](https://github.com/Fran6nd/zerospades/pull/26)), XRSpades
  ([#8](https://github.com/Detank2002/xrspades/pull/8)) and KyroSpades
  ([#82](https://github.com/Kyrope01/KyroSpades/pull/82)); in no release yet.
* Server: lsd, [`scripts/lsd/ext_ngmap.lua`](../scripts/lsd/ext_ngmap.lua),
  and piqueserver,
  [`scripts/piqueserver/ngmap.py`](../scripts/piqueserver/ngmap.py). Both send
  a `.ngmap` file kept beside the `.vxl`:

      ngmap_cli encode maps/foo.vxl maps/foo.ngmap

See [Extensions](../protocol/extensions/extension.md) for how the extension is negotiated.

---

Part of [AOSF](https://github.com/Detank2002/aosf), under [CC BY 4.0](LICENSE).
