import React from 'react';
import { createRoot } from 'react-dom/client';
import PdfGenerator from './PdfGenerator.jsx';

createRoot(document.getElementById('root')).render(
  <React.StrictMode><PdfGenerator /></React.StrictMode>
);
