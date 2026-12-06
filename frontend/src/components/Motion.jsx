import React, { useEffect, useRef, useState } from 'react';
import { motion, useInView, animate } from 'framer-motion';

// Shared animation pieces for the 2026-12-06 redesign. All of them respect "reduce motion" through the
// <MotionConfig reducedMotion="user"> in App.js.

const EASE = [0.22, 1, 0.36, 1];

/* slides its children in when they scroll into view; from = 'up' | 'left' | 'right' */
export const Reveal = ({ children, from = 'up', delay = 0, className = '', as = 'div', ...rest }) => {
  const offset = { up: { y: 40 }, left: { x: -60 }, right: { x: 60 }, none: {} }[from];
  const Tag = motion[as] || motion.div;
  return (
    <Tag className={className} initial={{ opacity: 0, ...offset }} whileInView={{ opacity: 1, x: 0, y: 0 }}
         viewport={{ once: true, amount: 0.2 }} transition={{ duration: 0.8, ease: EASE, delay }} {...rest}>
      {children}
    </Tag>
  );
};

/* parent + child variants for staggered lists */
export const stagger = (gap = 0.12, delay = 0) => ({
  hidden: {},
  show: { transition: { staggerChildren: gap, delayChildren: delay } },
});
export const rise = {
  hidden: { opacity: 0, y: 32 },
  show: { opacity: 1, y: 0, transition: { duration: 0.7, ease: EASE } },
};
export const slideIn = {
  hidden: { opacity: 0, x: 48 },
  show: { opacity: 1, x: 0, transition: { duration: 0.7, ease: EASE } },
};

/* headline whose words slide up one after another */
export const WordsUp = ({ text, className = '', delay = 0 }) => (
  <motion.span className={className} initial="hidden" animate="show" variants={stagger(0.08, delay)}
               aria-label={text}>
    {text.split(' ').map((w, i) => (
      <span key={i} aria-hidden="true" className="inline-block overflow-hidden align-bottom pb-[0.08em]">
        <motion.span className="inline-block" variants={{
          hidden: { y: '110%' }, show: { y: 0, transition: { duration: 0.9, ease: EASE } } }}>
          {w}&nbsp;
        </motion.span>
      </span>
    ))}
  </motion.span>
);

/* number that counts up the first time it is seen */
export const CountUp = ({ value, decimals = 0, suffix = '', className = '' }) => {
  const ref = useRef(null);
  const seen = useInView(ref, { once: true, amount: 0.6 });
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (!seen || typeof value !== 'number') return undefined;
    const c = animate(0, value, { duration: 1.6, ease: EASE, onUpdate: setShown });
    return () => c.stop();
  }, [seen, value]);
  if (typeof value !== 'number') return <span className={className}>–</span>;
  return (
    <span ref={ref} className={className}>
      {shown.toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}{suffix}
    </span>
  );
};

export default Reveal;
