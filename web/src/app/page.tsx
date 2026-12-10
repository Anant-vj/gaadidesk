import Link from "next/link";
import { Brand } from "../components/brand";
import { Simulator } from "../components/simulator";

const lanes = [
  { mark: "01", before: "A booking changes midway through a chat.", title: "Work from the latest request.", detail: "Keep the original conversation, superseded time and confirmed workshop slot visible together." },
  { mark: "02", before: "A safety complaint arrives between routine updates.", title: "Put urgent cases in front of the team.", detail: "The next action stays visible alongside the customer's words and a handover note." },
  { mark: "03", before: "An exchange enquiry is buried in a service thread.", title: "Keep the sales follow-up attached.", detail: "Give the team a clear reason to follow up and the exact line that prompted it." },
];

export default function Landing() {
  return <main className="landing">
    <header className="landing-nav page-width">
      <Brand />
      <nav aria-label="Main navigation"><a href="#workflow">How it works</a><a href="#simulator">Try a demo</a><Link href="/app" className="button primary">Open advisor desk <span aria-hidden="true">↗</span></Link></nav>
    </header>
    <section className="hero page-width" aria-labelledby="landing-title">
      <div className="hero-copy">
        <p className="section-kicker"><span className="line-mark" aria-hidden="true" /> For dealership service teams</p>
        <h1 id="landing-title">Every service<br className="wide-only" /> request has<br className="wide-only" /> a <em>next step.</em></h1>
        <p className="hero-description">Bring WhatsApp and SMS into one workshop desk. See what the customer asked for, what the calendar confirmed, and what your team needs to do next.</p>
        <div className="hero-actions"><Link href="/app" className="button primary">Open advisor desk <span aria-hidden="true">↗</span></Link><a className="button secondary" href="#simulator">Try an example <span aria-hidden="true">↓</span></a></div>
      </div>
      <div className="hero-art" aria-label="Saved booking example demonstrating the advisor desk">
        <div className="hero-card">
          <div className="hero-card-top"><span className="job-mark" aria-hidden="true">G</span><div><strong>Service appointment</strong><small>Maruti Baleno · Asha Patil</small></div><span className="badge badge-light">Saved example</span></div>
          <div className="hero-card-body">
            <div className="mini-label"><span>WhatsApp</span><span>10:42 am</span></div>
            <p lang="hi">नमस्ते, <mark>मंगलवार सुबह</mark> सर्विस के लिए जगह है?</p>
          </div>
          <div className="hero-routing"><span><i /> Requested</span><span className="route-rule" aria-hidden="true" /><span><i /> Confirmed</span></div>
          <div className="hero-decision"><small>Next step</small><strong>Review the confirmation reply.</strong><span>Tuesday morning · Confirmed in example</span></div>
          <div className="hero-card-footer"><span>WORKSHOP JOB CARD</span><span>EXAMPLE–011</span></div>
        </div>
      </div>
    </section>
    <div className="proof" aria-label="Development evaluation results">
      <div className="page-width proof-inner">
        <div><p className="section-kicker">Development evaluation</p><p>60 labelled practice conversations</p></div>
        <div><strong>96.21%</strong><span>Field accuracy</span></div>
        <div><strong>100%</strong><span>Escalation recall</span></div>
        <div><strong>0</strong><span>Duplicate tickets</span></div>
      </div>
    </div>
    <section className="workflow page-width" id="workflow">
      <div className="section-heading">
        <div><p className="section-kicker">From customer chat to workshop action</p><h2>One service desk.<br />Three ways to keep work moving.</h2></div>
        <p>A conversation can start on SMS and finish on WhatsApp. Give the advisor one place to read the history and take the next action.</p>
      </div>
      <div className="lane-list">
        {lanes.map((lane) => <article className="lane" key={lane.mark}><span className="lane-number">{lane.mark}</span>
          <p>{lane.before}</p><span aria-hidden="true" className="lane-arrow">↗</span>
          <div><h3>{lane.title}</h3><p>{lane.detail}</p></div></article>)}
      </div>
    </section>
    <div className="page-width"><Simulator /></div>
    <footer className="landing-footer"><div className="page-width footer-content">
      <div><Brand /><p>Synthetic product demonstration for dealership service workflows.</p></div>
      <Link href="/app" className="button primary">Open advisor desk <span aria-hidden="true">↗</span></Link>
    </div></footer>
  </main>;
}
