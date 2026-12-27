const fs = require("fs");
const path = require("path");

// The file is created by the Docker build, it is missing otherwise.
const VERSION_FILE = path.join(__dirname, "..", "dist", "version.json");

// Used when there is no version file.
const DEVELOPMENT_VERSION = {"commit": "development"};

function loadVersion() {
  if (!fs.existsSync(VERSION_FILE)) {
    return DEVELOPMENT_VERSION;
  }
  return JSON.parse(fs.readFileSync(VERSION_FILE, "utf8"));
}

module.exports = loadVersion();
