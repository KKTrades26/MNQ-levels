/* Username + passcode key derivation and AES-GCM for optional portfolio sync.
   The passcode never leaves the browser. Only a write token and ciphertext are uploaded. */
(function (root) {
  var ITERATIONS = 310000;
  var te = typeof TextEncoder !== "undefined" ? new TextEncoder() : null;
  var td = typeof TextDecoder !== "undefined" ? new TextDecoder() : null;

  function cryptoObj() {
    var c = root.crypto || (typeof crypto !== "undefined" ? crypto : null);
    if (!c || !c.subtle) throw new Error("This browser cannot encrypt. Use a current browser.");
    return c;
  }

  function asBytes(buf) {
    if (!buf) return new Uint8Array();
    if (buf instanceof Uint8Array) return buf;
    try { return new Uint8Array(buf); } catch (e) { return buf; }
  }

  function toB64(buf) {
    var bytes = asBytes(buf);
    var s = "";
    for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
    if (typeof btoa === "function") return btoa(s);
    return Buffer.from(bytes).toString("base64");
  }

  function fromB64(s) {
    if (typeof atob === "function") {
      var bin = atob(s);
      var out = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }
    return new Uint8Array(Buffer.from(s, "base64"));
  }

  function hex(buf) {
    var bytes = asBytes(buf);
    var out = "";
    for (var i = 0; i < bytes.length; i++) out += (bytes[i] < 16 ? "0" : "") + bytes[i].toString(16);
    return out;
  }

  function normalizeUsername(username) {
    return String(username || "").trim().toLowerCase();
  }

  function usernameError(username) {
    var user = normalizeUsername(username);
    if (!user) return "Please type a username.";
    if (user.length < 3) return "Username is too short. Use 3 to 20 characters.";
    if (user.length > 20) return "Username is too long. Use 3 to 20 characters.";
    if (!/^[a-z0-9_]+$/.test(user)) return "Username can only use letters, numbers, and underscore.";
    return "";
  }

  function validUsername(username) {
    return !usernameError(username);
  }

  function passcodeError(passcode) {
    var pass = String(passcode || "");
    if (!pass) return "Please type a passcode.";
    if (pass.length < 12) return "Passcode is too short. Use 12 to 128 characters. A short sentence is best.";
    if (pass.length > 128) return "Passcode is too long. Use 12 to 128 characters.";
    return "";
  }

  function validPasscode(passcode) {
    return !passcodeError(passcode);
  }

  function confirmError(passcode, confirm) {
    if (String(passcode || "") !== String(confirm || "")) return "The two passcodes do not match.";
    return "";
  }

  function loginInputError(username, passcode, confirm, creating) {
    return usernameError(username) || passcodeError(passcode) || (creating ? confirmError(passcode, confirm) : "");
  }

  async function pbkdf2(secret, salt, bits) {
    var c = cryptoObj();
    var base = await c.subtle.importKey("raw", te.encode(String(secret)), "PBKDF2", false, ["deriveBits"]);
    return c.subtle.deriveBits(
      { name: "PBKDF2", hash: "SHA-256", salt: te.encode(salt), iterations: ITERATIONS },
      base,
      bits
    );
  }

  async function sha256Hex(text) {
    var c = cryptoObj();
    var digest = await c.subtle.digest("SHA-256", te.encode(String(text)));
    return hex(digest);
  }

  async function deriveFromLogin(username, passcode) {
    var user = normalizeUsername(username);
    var pass = String(passcode || "");
    var badUser = usernameError(user);
    if (badUser) throw new Error(badUser);
    var badPass = passcodeError(pass);
    if (badPass) throw new Error(badPass);
    var encBits = await pbkdf2(pass, "mnq-portfolio-enc-v1|" + user, 256);
    var writeBits = await pbkdf2(pass, "mnq-portfolio-write-v1|" + user, 256);
    var c = cryptoObj();
    var aesKey = await c.subtle.importKey("raw", encBits, { name: "AES-GCM" }, false, ["encrypt", "decrypt"]);
    var writeToken = hex(writeBits);
    return {
      username: user,
      aesKey: aesKey,
      writeToken: writeToken,
      writeHash: await sha256Hex(writeToken),
    };
  }

  async function encryptJson(aesKey, obj) {
    var c = cryptoObj();
    var iv = c.getRandomValues(new Uint8Array(12));
    var plain = te.encode(JSON.stringify(obj));
    var cipher = await c.subtle.encrypt({ name: "AES-GCM", iv: iv }, aesKey, plain);
    return { iv: toB64(iv), ciphertext: toB64(cipher) };
  }

  async function decryptJson(aesKey, pack) {
    var c = cryptoObj();
    var iv = fromB64(pack.iv);
    var cipher = fromB64(pack.ciphertext);
    var plain = await c.subtle.decrypt({ name: "AES-GCM", iv: iv }, aesKey, cipher);
    return JSON.parse(td.decode(plain));
  }

  root.MNQPortfolioCrypto = {
    ITERATIONS: ITERATIONS,
    normalizeUsername: normalizeUsername,
    validUsername: validUsername,
    validPasscode: validPasscode,
    usernameError: usernameError,
    passcodeError: passcodeError,
    confirmError: confirmError,
    loginInputError: loginInputError,
    deriveFromLogin: deriveFromLogin,
    encryptJson: encryptJson,
    decryptJson: decryptJson,
    sha256Hex: sha256Hex,
    toB64: toB64,
    fromB64: fromB64,
  };
})(typeof window !== "undefined" ? window : global);
