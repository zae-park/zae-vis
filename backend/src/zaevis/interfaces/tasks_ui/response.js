"use strict";
function check(ok) { if (!ok) throw Error(); }
const uuid = s => typeof s==="string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(s);
const positive = n => Number.isSafeInteger(n) && n>0;
function shape(value,keys) {
  const expected=keys.split(" ");
  check(value && typeof value==="object" && !Array.isArray(value) &&
    Object.keys(value).length===expected.length && expected.every(k=>Object.hasOwn(value,k)));
}
function timestamp(s) {
  check(typeof s==="string" && /^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(s));
  const date=new Date(s);
  check(date.toISOString().slice(0,19)===s.slice(0,19));
  return date.getTime();
}
// UTC lexical order retains the server's microseconds, including at lease expiry.
function instant(s) {
  timestamp(s);
  return s.slice(0,19)+"."+(s.match(/\.(\d+)/)?.[1] || "").padEnd(6,"0");
}
// Reject duplicate object keys as well as truncated or oversized bodies.
async function readResponse(response, current) {
  const length=Number(response.headers.get("content-length"));
  check(response.headers.get("content-type")==="application/json" && positive(length) && length<=1048576);
  const reader=response.body.getReader(), bytes=new Uint8Array(length);
  let offset=0;
  try {
    while(true) {
      const {done,value}=await reader.read();
      check(current());
      if(done) break;
      bytes.set(value,offset);
      offset+=value.length;
    }
    check(offset===length);
  } finally { void reader.cancel().catch(()=>{}); }
  const raw=new TextDecoder("utf-8",{fatal:true}).decode(bytes);
  let keys=0;
  const data=JSON.parse(raw,(_,v)=>{
    if(v && typeof v==="object" && !Array.isArray(v)) keys+=Object.keys(v).length;
    return v;
  });
  const tokens=raw.match(/"(?:[^"\\]|\\.)*"\s*:?/g) || [];
  check(tokens.filter(t=>t.endsWith(":")).length===keys);
  return data;
}
