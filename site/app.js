// Orders page: signs in with Cognito (authorization code + PKCE) and shows the
// purchase orders and their invoices from GET /orders.
// Every value from the API is written with textContent, never as HTML.
"use strict";

(function () {
  const config = window.ORDERS_CONFIG;
  const KEYS = { verifier: "orders.pkce", state: "orders.state", token: "orders.token", expires: "orders.expires" };
  const memory = {};

  const store = {
    get(key) {
      try { return window.sessionStorage.getItem(key); } catch (error) { return memory[key] || null; }
    },
    set(key, value) {
      try { window.sessionStorage.setItem(key, value); } catch (error) { memory[key] = value; }
    },
    remove(key) {
      try { window.sessionStorage.removeItem(key); } catch (error) { /* storage unavailable */ }
      delete memory[key];
    },
  };

  const $ = (id) => document.getElementById(id);

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function randomString(bytes) {
    const values = new Uint8Array(bytes);
    window.crypto.getRandomValues(values);
    return base64Url(values);
  }

  function base64Url(bytes) {
    let binary = "";
    bytes.forEach((byte) => { binary += String.fromCharCode(byte); });
    return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  async function challengeFor(verifier) {
    const digest = await window.crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    return base64Url(new Uint8Array(digest));
  }

  async function signIn() {
    const verifier = randomString(48);
    const state = randomString(24);
    store.set(KEYS.verifier, verifier);
    store.set(KEYS.state, state);
    const params = new URLSearchParams({
      response_type: "code",
      client_id: config.clientId,
      redirect_uri: config.redirectUri,
      scope: "openid email",
      state: state,
      code_challenge_method: "S256",
      code_challenge: await challengeFor(verifier),
    });
    window.location.assign(`${config.authDomain}/oauth2/authorize?${params}`);
  }

  function signOut() {
    Object.values(KEYS).forEach((key) => store.remove(key));
    const params = new URLSearchParams({ client_id: config.clientId, logout_uri: config.logoutUri });
    window.location.assign(`${config.authDomain}/logout?${params}`);
  }

  async function finishSignIn(code, state) {
    window.history.replaceState(null, "", window.location.pathname);
    const expected = store.get(KEYS.state);
    const verifier = store.get(KEYS.verifier);
    store.remove(KEYS.state);
    store.remove(KEYS.verifier);
    if (!expected || state !== expected || !verifier) {
      throw new Error("The sign-in response did not match this browser session. Sign in again.");
    }
    const response = await fetch(`${config.authDomain}/oauth2/token`, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        grant_type: "authorization_code",
        client_id: config.clientId,
        code: code,
        redirect_uri: config.redirectUri,
        code_verifier: verifier,
      }),
    });
    if (!response.ok) throw new Error("Sign-in failed. Try again.");
    const tokens = await response.json();
    store.set(KEYS.token, tokens.access_token);
    store.set(KEYS.expires, String(Date.now() + (tokens.expires_in - 60) * 1000));
  }

  function currentToken() {
    const token = store.get(KEYS.token);
    const expires = Number(store.get(KEYS.expires) || 0);
    return token && Date.now() < expires ? token : null;
  }

  function show(id, visible) { $(id).hidden = !visible; }

  function showMessage(text, kind) {
    const message = $("message");
    message.textContent = text;
    message.className = `message ${kind || ""}`.trim();
    message.hidden = !text;
  }

  const money = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const quantity = new Intl.NumberFormat("en-US", { maximumFractionDigits: 3 });

  function when(value) {
    if (!value) return "";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
  }

  function badge(status) {
    const safe = /^[a-z_]+$/.test(status || "") ? status : "unknown";
    return element("span", `badge ${safe}`, status || "unknown");
  }

  function tile(value, label) {
    const node = element("div", "tile");
    node.append(element("div", "value", value), element("div", "label", label));
    return node;
  }

  function invoiceList(invoices) {
    const list = element("div", "invoices");
    if (!invoices.length) {
      list.append(element("p", "empty", "No invoices yet."));
      return list;
    }
    invoices.forEach((invoice) => {
      const row = element("div", "invoice");
      const head = element("div", "card-head");
      head.append(
        element("span", "uuid", invoice.uuid),
        badge(invoice.status),
        element("span", "muted", invoice.total === null ? "" : `Total ${money.format(invoice.total)}`),
        element("span", "muted", `Received ${when(invoice.received_at)}`),
      );
      row.append(head);
      if (invoice.reasons && invoice.reasons.length) {
        const reasons = element("ul", "reasons");
        invoice.reasons.forEach((reason) => reasons.append(element("li", null, reason)));
        row.append(reasons);
      }
      list.append(row);
    });
    return list;
  }

  function orderCard(order) {
    const card = element("article", "card");
    const head = element("div", "card-head");
    head.append(
      element("span", "id", order.order_id),
      badge(order.status),
      element("span", "muted", `Supplier ${order.supplier_rfc}`),
      element("span", "muted", order.created_at ? `Created ${order.created_at}` : ""),
    );
    card.append(head);

    const table = element("table");
    const header = element("tr");
    [["Line", ""], ["Description", ""], ["Ordered", "num"], ["Invoiced", "num"], ["Pending", "num"],
      [`Unit price (${order.currency})`, "num"]].forEach(([label, cls]) => header.append(element("th", cls, label)));
    const thead = element("thead");
    thead.append(header);
    const tbody = element("tbody");
    order.lines.forEach((line) => {
      const row = element("tr");
      row.append(
        element("td", null, line.line),
        element("td", null, `${line.description} (${line.unit})`),
        element("td", "num", quantity.format(line.quantity)),
        element("td", "num", quantity.format(line.invoiced)),
        element("td", "num", quantity.format(line.pending)),
        element("td", "num", money.format(line.unit_price)),
      );
      tbody.append(row);
    });
    table.append(thead, tbody);
    card.append(table, invoiceList(order.invoices));
    return card;
  }

  function render(data) {
    const invoices = data.orders.flatMap((order) => order.invoices).concat(data.invoices_without_order);
    const count = (status) => invoices.filter((invoice) => invoice.status === status).length;
    $("summary").replaceChildren(
      tile(data.orders.filter((order) => order.status === "open").length, "Open orders"),
      tile(count("matched"), "Matched invoices"),
      tile(count("needs_review"), "Invoices in review"),
      tile(count("received") + count("match_proposed"), "Invoices in progress"),
    );
    $("orders").replaceChildren(...(data.orders.length
      ? data.orders.map(orderCard) : [element("p", "empty", "No purchase orders yet.")]));
    $("unlinked").replaceChildren(invoiceList(data.invoices_without_order));
    show("truncated", Boolean(data.truncated));
    show("content", true);
  }

  async function load() {
    const token = currentToken();
    if (!token) {
      show("signed-out", true);
      return;
    }
    show("refresh", true);
    show("sign-out", true);
    showMessage("Loading…");
    const response = await fetch(`${config.apiUrl}/orders`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (response.status === 401) {
      store.remove(KEYS.token);
      showMessage("Your session expired. Sign in again.", "warning");
      show("content", false);
      show("signed-out", true);
      return;
    }
    if (!response.ok) throw new Error(`The orders could not be loaded (HTTP ${response.status}).`);
    render(await response.json());
    showMessage("");
  }

  async function start() {
    $("sign-in").addEventListener("click", () => { signIn().catch((error) => showMessage(error.message, "error")); });
    $("sign-out").addEventListener("click", signOut);
    $("refresh").addEventListener("click", () => { load().catch((error) => showMessage(error.message, "error")); });
    const params = new URLSearchParams(window.location.search);
    if (params.get("error")) {
      window.history.replaceState(null, "", window.location.pathname);
      showMessage("Sign-in was cancelled or failed.", "error");
    } else if (params.get("code")) {
      await finishSignIn(params.get("code"), params.get("state"));
    }
    await load();
  }

  start().catch((error) => {
    showMessage(error.message, "error");
    show("signed-out", true);
  });
})();
