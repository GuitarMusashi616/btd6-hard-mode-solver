//! Single-worker WebAssembly bridge. JS writes a request into the reserved
//! buffer, calls run, then copies the response before the next reserve.
#![allow(dead_code)]
mod sim;

use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::cell::RefCell;

thread_local! {
    static BUFFER: RefCell<Vec<u8>> = const {RefCell::new(Vec::new())};
    static MODEL: RefCell<Option<sim::Combat>> = const {RefCell::new(None)};
}

#[unsafe(no_mangle)]
pub extern "C" fn reserve(size: usize) -> *mut u8 {
    BUFFER.with_borrow_mut(|b| {
        b.resize(size, 0);
        b.as_mut_ptr()
    })
}

#[derive(serde::Deserialize)]
struct Request {
    wave: usize,
    towers: Vec<sim::Placed>,
    trace: bool,
    #[serde(default)]
    first_leak: bool,
}

fn execute(bytes: &[u8], init: bool) -> Result<Value> {
    if init {
        let combat: sim::Combat = serde_json::from_slice(bytes)?;
        sim::World::new(&combat)?;
        MODEL.set(Some(combat));
        return Ok(json!(true));
    }
    let req: Request = serde_json::from_slice(bytes)?;
    MODEL.with_borrow(|model| {
        let world = sim::World::new(model.as_ref().context("missing simulation data")?)?;
        if req.trace {
            world.trace(req.wave, &req.towers)
        } else {
            Ok(json!(world.run_round(
                req.wave,
                &req.towers,
                req.first_leak
            )?))
        }
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn run(init: bool) -> usize {
    BUFFER.with_borrow_mut(|buf| {
        let result = execute(buf, init).unwrap_or_else(|err| json!({"error": err.to_string()}));
        buf.clear();
        serde_json::to_writer(&mut *buf, &result).unwrap();
        buf.len()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn output() -> *const u8 {
    BUFFER.with_borrow(|b| b.as_ptr())
}
