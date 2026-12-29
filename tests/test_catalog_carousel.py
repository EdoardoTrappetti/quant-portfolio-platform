"""The read-only catalog must show every entry and keep source data as text."""
import unittest
from bs4 import BeautifulSoup
from src.dashboard.visual_identity import catalog_spotlight


def asset(number,exposure='new_category'):
    return {'asset_id':f'ASSET_{number}','ticker':f'ETF{number}','name':f'Fund {number}',
        'label':f'Area {number}','exposure':exposure,'product_type':'ETF',
        'kid_source':f'https://example.test/{number}.pdf'}


class CatalogCarouselTests(unittest.TestCase):
    def test_every_catalog_entry_is_reachable_including_new_exposures(self):
        assets=[asset(i) for i in range(10)]
        assets[3]['exposure']='developed_equity'
        assets[7]['exposure']='gold';assets[7]['product_type']='ETC'
        soup=BeautifulSoup(catalog_spotlight({'assets':assets}),'html.parser')
        cards=soup.select('.instrument-card')
        self.assertEqual(len(cards),len(assets))
        self.assertCountEqual([c['data-asset-id'] for c in cards],[a['asset_id'] for a in assets])
        self.assertEqual(len(soup.select('a[href]')),len(assets))
        self.assertIn('ETC',next(c for c in cards if c['data-asset-id']=='ASSET_7').get_text())
        self.assertEqual(soup.select_one('.instrument-rail')['tabindex'],'0')

    def test_external_fields_cannot_introduce_markup_or_script_links(self):
        row=asset(1);row.update(asset_id='" onmouseover="alert(1)',ticker='<img src=x onerror=alert(1)>',
            name='<script>alert(1)</script>',label='<svg onload=alert(1)>',kid_source='javascript:alert(1)')
        soup=BeautifulSoup(catalog_spotlight({'assets':[row]}),'html.parser')
        self.assertFalse(soup.select('script,img,svg[onload],a[href]'))
        self.assertFalse(any(key.startswith('on') for tag in soup.find_all(True) for key in tag.attrs))
        self.assertIn(row['name'],soup.get_text())
        self.assertEqual(soup.select_one('.instrument-card')['data-asset-id'],row['asset_id'])

    def test_empty_or_unavailable_catalog_does_not_show_a_fabricated_list(self):
        for data in (None,{}, {'assets':[]}):self.assertEqual(catalog_spotlight(data),'')


if __name__=='__main__':unittest.main()
