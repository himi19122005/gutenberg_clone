import Link from "next/link";
import type { Metadata } from "next";
export const metadata: Metadata = { title: "How proofreading works" };
export default function How() {
  return (
    <div className="wrap" style={{ maxWidth: 980 }}>
      <h1 className="page-title">How proofreading works</h1>
      <p className="serif muted" style={{ fontSize: "1.1rem", maxWidth: "62ch" }}>Traditional digitisation asks volunteers to read every word of every page, several times. Modern OCR gets most words right, so we ask people to look only where the machine is unsure.</p>
      <div className="steps" style={{ margin: "32px 0" }}>
        <div><h3>Scans go in</h3><p className="small muted">An administrator uploads the scanned pages of a public-domain book.</p></div>
        <div><h3>OCR reads them</h3><p className="small muted">Tesseract, a free open-source engine, turns each page into text on our own servers.</p></div>
        <div><h3>Doubts are highlighted</h3><p className="small muted">Several independent checks mark the words that may be wrong.</p></div>
        <div><h3>You decide</h3><p className="small muted">Compare each highlight with the scan, fix it or confirm it, and move on.</p></div>
      </div>
      <h2>What the colours mean</h2>
      <ul className="serif" style={{ lineHeight: 1.9 }}>
        <li><span className="badge red">Red</span> Strong signs of a mistake: the engine was unsure and the word isn&apos;t in the dictionary, or the line looks like noise.</li>
        <li><span className="badge yellow">Yellow</span> Uncertain: please verify against the scan. Old spellings and names are often correct.</li>
        <li><span className="badge green">Green</span> No significant problem detected. This is not a guarantee, which is why some clean pages also get a quick spot check.</li>
      </ul>
      <h2 style={{ marginTop: 32 }}>The signals behind a highlight</h2>
      <ul className="serif" style={{ lineHeight: 1.8 }}>
        <li><strong>OCR confidence</strong>: how sure the engine was about each word.</li>
        <li><strong>Dictionary</strong>: a word list built from tens of thousands of Project Gutenberg books plus Hunspell dictionaries, so old words like “thou” and “connexion” are not treated as errors.</li>
        <li><strong>Context</strong>: a language model of real book text notices when a common misreading fits badly (“bread arid butter”).</li>
        <li><strong>Page structure</strong>: unbalanced quotes, repeated lines, broken sentences, missing footnotes, page headers.</li>
      </ul>
      <h2 style={{ marginTop: 32 }}>Golden rules</h2>
      <ol className="serif" style={{ lineHeight: 1.8 }}>
        <li>Type what is printed, not what you think it should say. Never modernise spelling.</li>
        <li>If you can&apos;t tell, choose “Not sure”. An experienced volunteer will look.</li>
        <li>Every change is saved with its history, so mistakes can always be undone.</li>
      </ol>
      <p style={{ marginTop: 32 }}><Link className="btn primary" href="/volunteer">Start with five minutes</Link></p>
    </div>
  );
}
