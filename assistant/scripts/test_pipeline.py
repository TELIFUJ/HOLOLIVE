import copy,gzip,json,tempfile,unittest
from pathlib import Path
from update_pipeline import prepare_batch,validate
from restore_batch import restore

class PipelineTests(unittest.TestCase):
    def fixtures(self):
        c={'cards':[{'page_id':'1','code':'hBP02-084','image_url':'https://example.test/a.png','full_text_ja':'effect'}],'members':[{'id':'a'}],'failures':[],'catalogue':{'expected_results':1}}
        r={'rulings':{l:[{'qid':'Q1'}] for l in ['ja','en']},'coverage':{l:{'expected':1} for l in ['ja','en']},'changes':{'baseline':True}}
        return c,r
    def test_incomplete_and_empty_batches_rejected(self):
        c,r=self.fixtures();c['catalogue']['expected_results']=2
        with self.assertRaises(ValueError):validate(c,r)
        c['cards']=[];c['catalogue']['expected_results']=0
        with self.assertRaises(ValueError):validate(c,r)
    def test_failure_preserves_latest_and_restore_checks_bytes(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);c,r=self.fixtures();cp=p/'c.json';rp=p/'r.json';cp.write_text(json.dumps(c));rp.write_text(json.dumps(r));dest=p/'published'
            m=prepare_batch(dest,cp,rp);prior=(dest/'latest.json').read_bytes()
            c['failures']=[{'reason':'source_unavailable'}];cp.write_text(json.dumps(c))
            with self.assertRaises(ValueError):prepare_batch(dest,cp,rp)
            self.assertEqual(prior,(dest/'latest.json').read_bytes())
            restore(dest,m['batch_id']);self.assertEqual(prior,(dest/'latest.json').read_bytes())
            payload=dest/m['files']['catalogue']['path'];payload.write_bytes(gzip.compress(b'{}'))
            with self.assertRaises(ValueError):restore(dest,m['batch_id'])
            self.assertEqual(prior,(dest/'latest.json').read_bytes())
    def test_drop_guard(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);c,r=self.fixtures();old=copy.deepcopy(c);second=copy.deepcopy(old['cards'][0]);second['page_id']='2';old['cards'].append(second)
            cp=p/'c';rp=p/'r';cp.write_text(json.dumps(c));rp.write_text(json.dumps(r))
            with self.assertRaises(ValueError):prepare_batch(p/'d',cp,rp,old)

if __name__=='__main__':unittest.main()
