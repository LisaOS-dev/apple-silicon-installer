// SPDX-License-Identifier: MIT
//! The two files on the install's own ESP. Never issue a write.
#![no_std]
extern crate alloc;
use alloc::vec::Vec;
use sha2::{Digest, Sha256};

pub const MAX: usize = 32 * 1024 * 1024;
const HEADER: usize = 64;

pub fn choose(mut load: impl FnMut(&'static str) -> Option<Vec<u8>>) -> Option<Vec<u8>> {
    load("m1n1/boot.bin").or_else(|| load("m1n1/boot.prev"))
}

pub fn read(size: u64, mut fetch: impl FnMut(&mut [u8]) -> Option<usize>) -> Option<Vec<u8>> {
    if !(HEADER as u64 + 1..=(HEADER + MAX) as u64).contains(&size) {
        return None;
    }
    let mut fill = |mut dst: &mut [u8]| {
        while !dst.is_empty() {
            let n = fetch(dst)?;
            if n == 0 || n > dst.len() {
                return None;
            }
            dst = &mut dst[n..];
        }
        Some(())
    };
    let mut header = [0; HEADER];
    fill(&mut header)?;
    let len = size as usize - HEADER;
    if &header[..8] != b"LISAM1V1"
        || header[8..16] != (len as u64).to_le_bytes()
        || header[48..] != [0; 16]
    {
        return None;
    }
    let mut body = Vec::new();
    body.try_reserve_exact(len).ok()?;
    body.resize(len, 0);
    fill(&mut body)?;
    if Sha256::digest(&body)[..] != header[16..48] {
        return None;
    }
    Some(body)
}
