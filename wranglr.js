export default {
  async fetch(request) {
    const url = new URL(request.url);
    url.hostname = "storm2-op5h.netlify.app";
    url.protocol = "https:";
    return fetch(url.toString(), { method: request.method, headers: { "User-Agent": "Storm2/1.0" } });
  }
};
