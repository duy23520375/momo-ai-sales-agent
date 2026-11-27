import { DeskCheckStation } from "@/components/store/DeskCheckStation";
import { Hero } from "@/components/store/Hero";
import {
  AiShowcase,
  CategoryBento,
  CtaBand,
  FeaturedProducts,
  Manifesto,
  Marquee,
  Stats,
} from "@/components/store/HomeSections";

export default function HomePage() {
  return (
    <>
      <Hero />
      <Marquee />
      <CategoryBento />
      <Stats />
      <Manifesto />
      <FeaturedProducts />
      <DeskCheckStation />
      <AiShowcase />
      <CtaBand />
    </>
  );
}
