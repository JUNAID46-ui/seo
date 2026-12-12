import { Suspense } from 'react';
import CrawlView from '../../../components/CrawlView';

export default async function Page({ params }) {
  const { id } = await params;
  return <Suspense fallback={null}><CrawlView key={id} id={id} /></Suspense>;
}
