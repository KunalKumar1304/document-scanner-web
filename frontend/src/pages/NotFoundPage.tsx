import { Link } from 'react-router'

function NotFoundPage() {
  return (
    <section
      aria-labelledby="not-found-heading"
      className="flex min-h-[60vh] flex-col items-center justify-center px-6 py-12 text-center"
    >
      <p className="text-sm font-semibold uppercase tracking-widest text-blue-600 dark:text-blue-400">
        Error 404
      </p>

      <h1
        id="not-found-heading"
        className="mt-4 text-4xl font-bold text-slate-900 dark:text-slate-100"
      >
        Page not found
      </h1>

      <p className="mt-4 max-w-md text-slate-600 dark:text-slate-300">
        The page you are looking for does not exist.
      </p>

      <Link
        to="/"
        className="mt-8 inline-flex min-h-11 items-center justify-center rounded-lg bg-blue-600 px-5 py-3 font-medium text-white transition-colors hover:bg-blue-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 dark:hover:bg-blue-500 dark:focus-visible:outline-blue-400"
      >
        Return Home
      </Link>
    </section>
  )
}

export default NotFoundPage
