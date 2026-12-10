import { Suspense } from 'react';
import SpiderView from '../../../components/spider/SpiderView';

export default async function Page({ params }) {
  const { id } = await params;
  return <Suspense fallback={null}><SpiderView key={id} id={id} /></Suspense>;
}
