// SPDX-License-Identifier: MIT
use lisa_stage::{choose, read, MAX};
use sha2::{Digest, Sha256};
use std::io::Read;

fn wrapped(body: &[u8]) -> Vec<u8> {
    let mut bytes = b"LISAM1V1".to_vec();
    bytes.extend((body.len() as u64).to_le_bytes());
    bytes.extend(Sha256::digest(body));
    bytes.extend([0; 16]);
    bytes.extend(body);
    bytes
}

fn decode(mut src: &[u8]) -> Option<Vec<u8>> {
    read(src.len() as u64, |buf| src.read(buf).ok())
}

#[test]
fn ordered_files_and_only_payload() {
    let mut names = vec![];
    let result = choose(|name| {
        names.push(name);
        decode(&wrapped(b"new"))
    });
    assert_eq!(names, ["m1n1/boot.bin"]);
    assert_eq!(result.unwrap(), b"new");
    for bad in [
        None,
        Some(b"bare".to_vec()),
        Some(wrapped(b"")),
        Some(wrapped(b"old")[..65].to_vec()),
    ] {
        let mut names = vec![];
        let result = choose(|name| {
            names.push(name);
            if names.len() == 1 {
                bad.as_deref().and_then(decode)
            } else {
                decode(&wrapped(b"old"))
            }
        });
        assert_eq!(names, ["m1n1/boot.bin", "m1n1/boot.prev"]);
        assert_eq!(result.unwrap(), b"old");
    }
    assert!(choose(|_| decode(b"bad")).is_none());
}

#[test]
fn damaged_header_body_and_length() {
    let bytes = wrapped(b"new");
    for n in 0..bytes.len() {
        assert!(decode(&bytes[..n]).is_none());
        let mut bad = bytes.clone();
        bad[n] ^= 1;
        assert!(decode(&bad).is_none(), "byte {n}");
    }
    assert!(decode(&[bytes.as_slice(), b"x"].concat()).is_none());
    assert_eq!(MAX, 32 * 1024 * 1024);
    for n in [MAX as u64 + 65, u64::MAX] {
        assert!(read(n, |_| panic!("oversize read")).is_none());
    }
}

#[test]
fn short_reads_errors_and_zero_progress() {
    let bytes = wrapped(b"new");
    let mut src = &bytes[..];
    assert_eq!(
        read(bytes.len() as u64, |b| src.read(&mut b[..1]).ok()).unwrap(),
        b"new"
    );
    for fail in [None, Some(0)] {
        let mut src = &bytes[..64];
        assert!(read(bytes.len() as u64, |b| if src.is_empty() {
            fail
        } else {
            src.read(b).ok()
        })
        .is_none());
    }
}
