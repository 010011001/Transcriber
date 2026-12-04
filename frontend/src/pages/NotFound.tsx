import { Link } from 'react-router-dom';

export default function NotFound() {
  return <section className="mx-auto max-w-xl px-6 py-16">
    <h1 className="text-3xl font-bold">Page not found</h1>
    <p className="my-4">Check the address or choose where to go next.</p>
    <Link className="text-primary underline" to="/">Home</Link>
    <Link className="ml-4 text-primary underline" to="/help">Help and guides</Link>
  </section>;
}
