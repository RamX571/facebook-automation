// Backups are unmodified public Facebook profile pictures, keyed by Page ID, never by slot.
const backups = new Map([
  ["1559876567189510", "./avatars/1559876567189510.jpg"],
  ["1401617123045294", "./avatars/1401617123045294.jpg"],
  ["1434761316397045", "./avatars/1434761316397045.png"],
  ["1496423673554416", "./avatars/1496423673554416.jpg"],
]);
const lookups = new Map();

async function currentPhoto(id) {
  const response = await fetch("https://graph.facebook.com/" + id + "/picture?type=large&redirect=false", {
    credentials: "omit",
    referrerPolicy: "no-referrer",
    signal: AbortSignal.timeout(5000),
  });
  if (!response.ok) throw new Error("Profile unavailable");
  const { data } = await response.json();
  // Meta also returns HTTP 200 for its generic question-mark image.
  if (data?.is_silhouette === true) return "";
  const url = new URL(data.url);
  if (
    data.is_silhouette !== false ||
    url.protocol !== "https:" ||
    !url.hostname.endsWith(".fbcdn.net") ||
    url.username ||
    url.password ||
    url.port
  )
    throw new Error("Invalid profile picture");
  return url.href;
}

function sources(account) {
  const id = String(account.id || "");
  if (!/^\d+$/.test(id)) return {};
  const backup = backups.get(id);
  // Share one lookup across every appearance of a Page, including the video library.
  if (!lookups.has(id) || lookups.get(id).expires <= Date.now()) {
    lookups.set(id, {
      url: currentPhoto(id).catch(() => backup),
      expires: Date.now() + 15 * 60 * 1000,
    });
  }
  return { backup, url: lookups.get(id).url };
}

export function avatar(account = {}) {
  const node = document.createElement("span");
  node.className = "avatar";
  node.setAttribute("aria-hidden", "true");
  node.title = String(account.name || "").trim();
  const initials = node.title
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => Array.from(word)[0])
    .join("")
    .toUpperCase();
  node.dataset.initials = initials || "—";

  function show(src, previous) {
    const image = new Image();
    image.alt = "";
    image.referrerPolicy = "no-referrer";
    image.decoding = "async";
    image.hidden = true;
    image.onload = () => {
      image.hidden = false;
      previous?.remove();
    };
    image.onerror = () => image.remove();
    image.src = src;
    node.append(image);
    return image;
  }
  const { backup, url } = sources(account);
  const cached = backup ? show(backup) : null;
  url?.then((src) => {
    if (!src) cached?.remove();
    else if (src !== backup) show(src, cached);
  });
  return node;
}
