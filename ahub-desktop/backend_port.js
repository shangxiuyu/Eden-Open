"use strict";

const net = require("net");

function packagedAppMustOwnBackend(isPackaged) {
  return Boolean(isPackaged);
}

function allocateLoopbackPort({ createServer = net.createServer } = {}) {
  return new Promise((resolve, reject) => {
    const server = createServer();
    let settled = false;
    const finish = (callback, value) => {
      if (settled) return;
      settled = true;
      callback(value);
    };

    server.once("error", (error) => finish(reject, error));
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = address && typeof address !== "string" ? address.port : 0;
      server.close((error) => {
        if (error) {
          finish(reject, error);
          return;
        }
        if (!Number.isInteger(port) || port < 1) {
          finish(reject, new Error("Could not allocate a loopback port"));
          return;
        }
        finish(resolve, port);
      });
    });
  });
}

module.exports = {
  allocateLoopbackPort,
  packagedAppMustOwnBackend,
};
