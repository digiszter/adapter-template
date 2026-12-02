#!/usr/bin/env python3
"""A throwaway test CA and a server certificate for localhost and 127.0.0.1, with openssl: for the mock School OS over
HTTPS (the tests, the host trial). The CA has the extensions a strict verifier asks for (Python 3.13 verifies with
VERIFY_X509_STRICT: key usage on the CA, the key identifiers on the server certificate).

  tools/test_ca.py DIR [NAME...]    DIR/ca.pem, DIR/cert.pem, DIR/key.pem (the server certificate also for NAMEs)
Never a real host's CA: a test CA's key is on the disk of whoever made it."""

import os
import subprocess
import sys


def make(directory, names=()):
    os.makedirs(directory, exist_ok=True)
    path = lambda name: os.path.join(directory, name)

    def run(*args):
        subprocess.run(["openssl"] + list(args), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-days", "2",
        "-subj", "/CN=Adapter template test CA", "-keyout", path("ca.key"), "-out", path("ca.pem"),
        "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        "-addext", "subjectKeyIdentifier=hash")
    run("req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=localhost",
        "-keyout", path("key.pem"), "-out", path("req.pem"))
    with open(path("ext.cnf"), "w") as handle:
        alt = ",".join(["DNS:localhost", "IP:127.0.0.1"] + ["DNS:%s" % n for n in names])
        handle.write("subjectAltName=%s\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                     "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n"
                     % alt)
    run("x509", "-req", "-in", path("req.pem"), "-CA", path("ca.pem"), "-CAkey", path("ca.key"), "-CAcreateserial",
        "-days", "2", "-extfile", path("ext.cnf"), "-out", path("cert.pem"))
    for name in ("req.pem", "ext.cnf", "ca.srl"):
        if os.path.exists(path(name)):
            os.unlink(path(name))
    return path("ca.pem"), path("cert.pem"), path("key.pem")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        sys.exit(2)
    print("\n".join(make(sys.argv[1], sys.argv[2:])))
