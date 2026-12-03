const fs = require('fs');
const os = require('os');
const path = require('path');

const LEVELDB_MAGIC = 0xdb4775248b80fb57n;
const WAL_BLOCK_SIZE = 32768;
const WAL_HEADER_SIZE = 7;

function readVarint32(buf, start) {
  let result = 0;
  let shift = 0;
  let pos = start;
  while (pos < buf.length) {
    const b = buf[pos++];
    result |= (b & 0x7f) << shift;
    if ((b & 0x80) === 0) {
      return { value: result >>> 0, nextOffset: pos };
    }
    shift += 7;
    if (shift >= 35) break;
  }
  throw new Error('Malformed varint32 in LevelDB buffer');
}

function readVarint64(buf, start) {
  let result = 0n;
  let shift = 0n;
  let pos = start;
  while (pos < buf.length) {
    const b = BigInt(buf[pos++]);
    result |= (b & 0x7fn) << shift;
    if ((b & 0x80n) === 0n) {
      return { value: result, nextOffset: pos };
    }
    shift += 7n;
    if (shift >= 70n) break;
  }
  throw new Error('Malformed varint64 in LevelDB buffer');
}

function readLengthPrefixedSlice(buf, start) {
  const { value: len, nextOffset } = readVarint32(buf, start);
  const end = nextOffset + len;
  if (end > buf.length) {
    throw new Error('Truncated length-prefixed slice in LevelDB buffer');
  }
  return { slice: buf.subarray(nextOffset, end), nextOffset: end };
}

/**
 * Pure-JS Snappy block uncompressor (used by Chromium LevelDB SSTables).
 */
function uncompressSnappy(input) {
  if (!Buffer.isBuffer(input)) input = Buffer.from(input);
  if (input.length === 0) return Buffer.alloc(0);

  const { value: uncompressedLen, nextOffset } = readVarint32(input, 0);
  const out = Buffer.allocUnsafe(uncompressedLen);
  let inPos = nextOffset;
  let outPos = 0;

  while (inPos < input.length) {
    const tag = input[inPos++];
    const type = tag & 0x03;

    if (type === 0) {
      const lenMinus1 = tag >> 2;
      let len;
      if (lenMinus1 < 60) {
        len = lenMinus1 + 1;
      } else {
        const extraBytes = lenMinus1 - 59;
        if (inPos + extraBytes > input.length) {
          throw new Error('Truncated Snappy literal length');
        }
        let val = 0;
        for (let i = 0; i < extraBytes; i++) {
          val |= input[inPos++] << (8 * i);
        }
        len = (val >>> 0) + 1;
      }
      if (inPos + len > input.length || outPos + len > uncompressedLen) {
        throw new Error('Snappy literal out of bounds');
      }
      input.copy(out, outPos, inPos, inPos + len);
      inPos += len;
      outPos += len;
    } else {
      let len;
      let offset;
      if (type === 1) {
        len = ((tag >> 2) & 0x07) + 4;
        if (inPos >= input.length) throw new Error('Truncated Snappy copy1');
        offset = ((tag & 0xe0) << 3) | input[inPos++];
      } else if (type === 2) {
        len = (tag >> 2) + 1;
        if (inPos + 2 > input.length) throw new Error('Truncated Snappy copy2');
        offset = input.readUInt16LE(inPos);
        inPos += 2;
      } else {
        len = (tag >> 2) + 1;
        if (inPos + 4 > input.length) throw new Error('Truncated Snappy copy4');
        offset = input.readUInt32LE(inPos);
        inPos += 4;
      }

      if (offset <= 0 || offset > outPos || outPos + len > uncompressedLen) {
        throw new Error('Snappy back-reference out of bounds');
      }
      // Byte-by-byte copy preserves overlapping RLE matches where offset < len.
      for (let i = 0; i < len; i++) {
        out[outPos] = out[outPos - offset];
        outPos++;
      }
    }
  }

  if (outPos !== uncompressedLen) {
    throw new Error(`Snappy size mismatch: expected ${uncompressedLen}, got ${outPos}`);
  }
  return out;
}

/**
 * Parse LevelDB write-ahead / manifest log records across 32KB physical blocks.
 */
function parseWalRecords(buf) {
  if (!Buffer.isBuffer(buf)) buf = Buffer.from(buf);
  const records = [];
  let pos = 0;
  let fragmented = [];

  while (pos < buf.length) {
    const blockOffset = pos % WAL_BLOCK_SIZE;
    const blockRemaining = WAL_BLOCK_SIZE - blockOffset;
    if (blockRemaining < WAL_HEADER_SIZE) {
      pos += blockRemaining;
      continue;
    }
    if (pos + WAL_HEADER_SIZE > buf.length) break;

    const crc = buf.readUInt32LE(pos);
    const len = buf.readUInt16LE(pos + 4);
    const recType = buf[pos + 6];

    // Zero-filled tail / preallocated block
    if (crc === 0 && len === 0 && recType === 0) {
      pos += blockRemaining;
      continue;
    }

    // Standard records: 1=FULL, 2=FIRST, 3=MIDDLE, 4=LAST
    // Chromium recyclable records: 5=FULL, 6=FIRST, 7=MIDDLE, 8=LAST (+4-byte log_number)
    const isRecyclable = recType >= 5 && recType <= 8;
    const baseType = isRecyclable ? recType - 4 : recType;
    const headerSize = isRecyclable ? WAL_HEADER_SIZE + 4 : WAL_HEADER_SIZE;

    if (len < (isRecyclable ? 4 : 0) || pos + WAL_HEADER_SIZE + len > buf.length) {
      break;
    }

    const payloadStart = pos + headerSize;
    const payloadLen = isRecyclable ? len - 4 : len;
    const payload = buf.subarray(payloadStart, payloadStart + payloadLen);
    pos += WAL_HEADER_SIZE + len;

    if (baseType === 1) {
      fragmented = [];
      records.push(payload);
    } else if (baseType === 2) {
      fragmented = [payload];
    } else if (baseType === 3) {
      if (fragmented.length > 0) fragmented.push(payload);
    } else if (baseType === 4) {
      if (fragmented.length > 0) {
        fragmented.push(payload);
        records.push(Buffer.concat(fragmented));
        fragmented = [];
      }
    }
  }

  return records;
}

/**
 * Parse a LevelDB WriteBatch record into `{ userKey, seq, type, value }` mutations.
 */
function parseWriteBatch(buf) {
  if (!Buffer.isBuffer(buf) || buf.length < 12) return [];
  const baseSeq = buf.readBigUInt64LE(0);
  const count = buf.readUInt32LE(8);
  const entries = [];
  let pos = 12;

  for (let i = 0; i < count && pos < buf.length; i++) {
    const valType = buf[pos++];
    const keyRes = readLengthPrefixedSlice(buf, pos);
    pos = keyRes.nextOffset;
    if (valType === 1) {
      const valRes = readLengthPrefixedSlice(buf, pos);
      pos = valRes.nextOffset;
      entries.push({
        userKey: keyRes.slice,
        seq: baseSeq + BigInt(i),
        type: 1,
        value: valRes.slice,
      });
    } else if (valType === 0) {
      entries.push({
        userKey: keyRes.slice,
        seq: baseSeq + BigInt(i),
        type: 0,
        value: null,
      });
    } else {
      break;
    }
  }
  return entries;
}

function readBlockHandle(buf, start) {
  const offRes = readVarint64(buf, start);
  const sizeRes = readVarint64(buf, offRes.nextOffset);
  return {
    offset: Number(offRes.value),
    size: Number(sizeRes.value),
    nextOffset: sizeRes.nextOffset,
  };
}

function decompressBlock(fileBuf, handle) {
  const { offset, size } = handle;
  if (offset < 0 || size < 0 || offset + size + 1 > fileBuf.length) {
    throw new Error('LevelDB block handle out of bounds');
  }
  const raw = fileBuf.subarray(offset, offset + size);
  const compressionType = fileBuf[offset + size];
  if (compressionType === 0) return raw;
  if (compressionType === 1) return uncompressSnappy(raw);
  throw new Error(`Unsupported LevelDB block compression type: ${compressionType}`);
}

function parseBlockEntries(blockBuf) {
  if (blockBuf.length < 4) return [];
  const numRestarts = blockBuf.readUInt32LE(blockBuf.length - 4);
  const entriesEnd = blockBuf.length - 4 - numRestarts * 4;
  if (entriesEnd < 0) return [];

  const entries = [];
  let pos = 0;
  let prevKey = Buffer.alloc(0);

  while (pos < entriesEnd) {
    const sharedRes = readVarint32(blockBuf, pos);
    const nonSharedRes = readVarint32(blockBuf, sharedRes.nextOffset);
    const valLenRes = readVarint32(blockBuf, nonSharedRes.nextOffset);
    pos = valLenRes.nextOffset;

    const shared = sharedRes.value;
    const nonShared = nonSharedRes.value;
    const valLen = valLenRes.value;

    if (pos + nonShared + valLen > entriesEnd) break;

    const key = Buffer.concat([
      prevKey.subarray(0, shared),
      blockBuf.subarray(pos, pos + nonShared),
    ]);
    pos += nonShared;

    const value = blockBuf.subarray(pos, pos + valLen);
    pos += valLen;

    prevKey = key;
    entries.push({ key, value });
  }
  return entries;
}

/**
 * Parse a LevelDB `.ldb` SSTable into `{ userKey, seq, type, value }` records.
 */
function parseSstable(buf) {
  if (!Buffer.isBuffer(buf)) buf = Buffer.from(buf);
  if (buf.length < 48) return [];

  const footer = buf.subarray(buf.length - 48);
  const magic = footer.readBigUInt64LE(40);
  if (magic !== LEVELDB_MAGIC) {
    throw new Error('Invalid LevelDB SSTable magic number');
  }

  const metaHandle = readBlockHandle(footer, 0);
  const indexHandle = readBlockHandle(footer, metaHandle.nextOffset);
  const indexBlock = decompressBlock(buf, indexHandle);
  const indexEntries = parseBlockEntries(indexBlock);

  const records = [];
  for (const idxEntry of indexEntries) {
    const dataHandle = readBlockHandle(idxEntry.value, 0);
    const dataBlock = decompressBlock(buf, dataHandle);
    const dataEntries = parseBlockEntries(dataBlock);
    for (const item of dataEntries) {
      if (item.key.length < 8) continue;
      const userKey = item.key.subarray(0, item.key.length - 8);
      const tag64 = item.key.readBigUInt64LE(item.key.length - 8);
      const valType = Number(tag64 & 0xffn);
      const seq = tag64 >> 8n;
      records.push({
        userKey,
        seq,
        type: valType,
        value: valType === 1 ? item.value : null,
      });
    }
  }
  return records;
}

/**
 * Parse a LevelDB `MANIFEST-*` file to discover active `.ldb` table numbers and WAL log numbers.
 */
function parseManifest(buf) {
  const records = parseWalRecords(buf);
  const activeFiles = new Set();
  let logNumber = null;
  let prevLogNumber = null;

  for (const rec of records) {
    let pos = 0;
    while (pos < rec.length) {
      const tagRes = readVarint32(rec, pos);
      const tag = tagRes.value;
      pos = tagRes.nextOffset;

      if (tag === 1) {
        // kComparator
        pos = readLengthPrefixedSlice(rec, pos).nextOffset;
      } else if (tag === 2) {
        // kLogNumber
        const r = readVarint64(rec, pos);
        logNumber = Number(r.value);
        pos = r.nextOffset;
      } else if (tag === 3 || tag === 4) {
        // kNextFileNumber / kLastSequence
        pos = readVarint64(rec, pos).nextOffset;
      } else if (tag === 5) {
        // kCompactPointer: level + internalKey
        pos = readVarint32(rec, pos).nextOffset;
        pos = readLengthPrefixedSlice(rec, pos).nextOffset;
      } else if (tag === 6) {
        // kDeletedFile: level + fileNumber
        pos = readVarint32(rec, pos).nextOffset;
        const fileRes = readVarint64(rec, pos);
        activeFiles.delete(Number(fileRes.value));
        pos = fileRes.nextOffset;
      } else if (tag === 7) {
        // kNewFile: level + number + fileSize + smallest + largest
        pos = readVarint32(rec, pos).nextOffset;
        const numRes = readVarint64(rec, pos);
        activeFiles.add(Number(numRes.value));
        pos = readVarint64(rec, numRes.nextOffset).nextOffset;
        pos = readLengthPrefixedSlice(rec, pos).nextOffset;
        pos = readLengthPrefixedSlice(rec, pos).nextOffset;
      } else if (tag === 9) {
        // kPrevLogNumber
        const r = readVarint64(rec, pos);
        prevLogNumber = Number(r.value);
        pos = r.nextOffset;
      } else {
        // Unknown VersionEdit tag: stop parsing this edit safely.
        break;
      }
    }
  }

  return {
    activeFileNumbers: activeFiles,
    logNumber,
    prevLogNumber,
  };
}

/**
 * Decode Chromium Blink DOMStorage string format:
 *   prefix `0x00` => UTF-16LE
 *   prefix `0x01` => Latin1 (8-bit code units)
 */
function decodeChromiumStorageString(buf) {
  if (!Buffer.isBuffer(buf) || buf.length === 0) return '';
  const format = buf[0];
  const payload = buf.subarray(1);
  if (format === 0) {
    return payload.toString('utf16le');
  }
  if (format === 1) {
    return payload.toString('latin1');
  }
  return buf.toString('utf8');
}

/**
 * Decode a LevelDB key/value pair if it represents a first-party Chromium LocalStorage entry:
 *   userKey = '_' + <origin> + '\x00' + <encodedKey>
 */
function parseLocalStorageEntry(userKeyBuf, valueBuf) {
  if (!Buffer.isBuffer(userKeyBuf) || userKeyBuf.length < 3 || userKeyBuf[0] !== 0x5f) {
    return null;
  }
  const nullIdx = userKeyBuf.indexOf(0x00, 1);
  if (nullIdx <= 1 || nullIdx + 1 >= userKeyBuf.length) {
    return null;
  }

  const rawOrigin = userKeyBuf.subarray(1, nullIdx).toString('utf8');
  // Skip Chromium partitioned third-party StorageKeys (contain `^`).
  if (!rawOrigin || rawOrigin.includes('^')) {
    return null;
  }

  let normalizedOrigin = '';
  try {
    const parsed = new URL(rawOrigin);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null;
    normalizedOrigin = parsed.origin;
  } catch (_) {
    return null;
  }

  const key = decodeChromiumStorageString(userKeyBuf.subarray(nullIdx + 1));
  const value = valueBuf ? decodeChromiumStorageString(valueBuf) : '';
  return { origin: normalizedOrigin, key, value };
}

function fileNumberFromName(name) {
  const m = /^(\d+)\.(ldb|log)$/i.exec(String(name || ''));
  return m ? Number(m[1]) : null;
}

/**
 * Safely snapshot Chrome's `Local Storage/leveldb` directory and reconstruct live `origin -> { key: value }`.
 */
function readChromiumLocalStorage(leveldbDir, options = {}) {
  if (!leveldbDir || !fs.existsSync(leveldbDir)) {
    return {
      origins: {},
      originCount: 0,
      entryCount: 0,
      ldbFilesRead: 0,
      logFilesRead: 0,
    };
  }

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'eden-chrome-ls-'));
  try {
    const allNames = fs.readdirSync(leveldbDir);
    let manifestInfo = null;

    if (allNames.includes('CURRENT')) {
      try {
        const manifestName = fs.readFileSync(path.join(leveldbDir, 'CURRENT'), 'utf8').trim();
        const manifestSrc = path.join(leveldbDir, manifestName);
        if (manifestName && fs.existsSync(manifestSrc)) {
          const manifestBuf = fs.readFileSync(manifestSrc);
          manifestInfo = parseManifest(manifestBuf);
        }
      } catch (_) {
        manifestInfo = null;
      }
    }

    const ldbNames = [];
    const logNames = [];
    for (const name of allNames) {
      const lower = name.toLowerCase();
      const num = fileNumberFromName(name);
      if (lower.endsWith('.ldb')) {
        if (!manifestInfo || (num !== null && manifestInfo.activeFileNumbers.has(num))) {
          ldbNames.push(name);
        }
      } else if (lower.endsWith('.log')) {
        if (
          !manifestInfo ||
          manifestInfo.logNumber === null ||
          (num !== null && (num >= manifestInfo.logNumber || num === manifestInfo.prevLogNumber))
        ) {
          logNames.push(name);
        }
      }
    }

    // Track highest-sequence mutation per raw LevelDB userKey.
    const latestByUserKey = new Map();
    const applyRecord = (rec) => {
      if (!rec || !rec.userKey || rec.userKey.length < 3 || rec.userKey[0] !== 0x5f) return;
      const mapKey = rec.userKey.toString('hex');
      const prev = latestByUserKey.get(mapKey);
      if (!prev || rec.seq >= prev.seq) {
        latestByUserKey.set(mapKey, {
          seq: rec.seq,
          type: rec.type,
          userKey: rec.userKey,
          value: rec.value,
        });
      }
    };

    let ldbFilesRead = 0;
    for (const name of ldbNames.sort()) {
      const src = path.join(leveldbDir, name);
      const dst = path.join(tmpDir, name);
      try {
        fs.copyFileSync(src, dst);
        const buf = fs.readFileSync(dst);
        for (const rec of parseSstable(buf)) {
          applyRecord(rec);
        }
        ldbFilesRead++;
      } catch (err) {
        if (typeof options.onWarn === 'function') options.onWarn(name, err);
      }
    }

    let logFilesRead = 0;
    for (const name of logNames.sort()) {
      const src = path.join(leveldbDir, name);
      const dst = path.join(tmpDir, name);
      try {
        fs.copyFileSync(src, dst);
        const buf = fs.readFileSync(dst);
        for (const batchBuf of parseWalRecords(buf)) {
          for (const rec of parseWriteBatch(batchBuf)) {
            applyRecord(rec);
          }
        }
        logFilesRead++;
      } catch (err) {
        if (typeof options.onWarn === 'function') options.onWarn(name, err);
      }
    }

    const origins = {};
    let entryCount = 0;
    for (const rec of latestByUserKey.values()) {
      if (rec.type !== 1) continue;
      const parsed = parseLocalStorageEntry(rec.userKey, rec.value);
      if (!parsed) continue;
      if (!origins[parsed.origin]) origins[parsed.origin] = {};
      origins[parsed.origin][parsed.key] = parsed.value;
      entryCount++;
    }

    return {
      origins,
      originCount: Object.keys(origins).length,
      entryCount,
      ldbFilesRead,
      logFilesRead,
    };
  } finally {
    try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch (_) {}
  }
}

module.exports = {
  readVarint32,
  readVarint64,
  uncompressSnappy,
  parseWalRecords,
  parseWriteBatch,
  parseSstable,
  parseManifest,
  decodeChromiumStorageString,
  parseLocalStorageEntry,
  readChromiumLocalStorage,
};
