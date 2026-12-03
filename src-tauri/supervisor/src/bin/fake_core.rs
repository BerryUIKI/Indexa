//! A stand-in for the Python core, used only by the supervisor's tests.
//!
//! It implements exactly the contract the shell depends on and nothing else: the
//! ready line, a token-checked `/v1/health`, and exit on stdin EOF. `/test/exit`
//! asks it to die, which is how the restart policy is exercised without sleeping
//! on a timer.
//!
//! The real core's half of this contract is covered from the Python side in
//! `tests/test_api_process.py`.

use std::{
    env,
    io::{BufRead, BufReader, Write},
    net::{TcpListener, TcpStream},
    process,
    sync::Arc,
    thread,
};

const HEALTH_OK: &str = r#"{"status":"ok","version":"0.0.0","schema_version":1}"#;

const UNAUTHORIZED: &str = concat!(
    r#"{"type":"urn:indexa:problem:unauthorized","title":"Unauthorized","status":401,"#,
    r#""detail":"The bearer token does not match this launch.","instance":"/v1/health"}"#
);

fn main() {
    let token = Arc::new(env::var("INDEXA_API_TOKEN").expect("INDEXA_API_TOKEN is required"));
    let database = env::var("INDEXA_DB_PATH").expect("INDEXA_DB_PATH is required");

    // ADR-015 decision 4: the token reaches the core through the environment and
    // never through argv, which every process on the machine can read. The
    // stand-in refuses to run if the supervisor ever regresses on this.
    if env::args().any(|argument| argument.contains(token.as_str())) {
        eprintln!("the launch token was passed on the command line");
        process::exit(3);
    }

    std::fs::File::create(&database).expect("could not create the database file");

    let listener = TcpListener::bind(("127.0.0.1", 0)).expect("could not bind a port");
    let port = listener.local_addr().expect("no local address").port();
    println!("INDEXA_API_READY port={port}");
    std::io::stdout().flush().expect("could not flush stdout");

    if env::var("INDEXA_SHUTDOWN_ON_STDIN").as_deref() == Ok("1") {
        thread::spawn(|| {
            let mut buffer = String::new();
            let _ = std::io::stdin().read_line(&mut buffer);
            process::exit(0);
        });
    }

    for stream in listener.incoming().flatten() {
        let token = Arc::clone(&token);
        thread::spawn(move || {
            let _ = serve(stream, &token);
        });
    }
}

fn serve(mut stream: TcpStream, token: &str) -> std::io::Result<()> {
    let mut reader = BufReader::new(stream.try_clone()?);

    let mut request_line = String::new();
    reader.read_line(&mut request_line)?;
    let path = request_line
        .split_whitespace()
        .nth(1)
        .unwrap_or("/")
        .to_string();

    let mut authorized = false;
    loop {
        let mut header = String::new();
        if reader.read_line(&mut header)? == 0 {
            break;
        }
        let header = header.trim_end();
        if header.is_empty() {
            break;
        }
        if let Some((name, value)) = header.split_once(':') {
            if name.eq_ignore_ascii_case("authorization") {
                authorized = value.trim() == format!("Bearer {token}");
            }
        }
    }

    let (status, body) = if authorized {
        ("200 OK", HEALTH_OK.to_string())
    } else {
        ("401 Unauthorized", UNAUTHORIZED.to_string())
    };

    write!(
        stream,
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    )?;
    stream.flush()?;

    if path == "/test/exit" {
        thread::spawn(|| {
            thread::sleep(std::time::Duration::from_millis(10));
            process::exit(0);
        });
    }
    Ok(())
}
