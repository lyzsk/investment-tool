package cn.sichu.market.mapper;

import cn.sichu.market.entity.IndexConstituentCoverage;
import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import org.apache.ibatis.annotations.Mapper;

/**
 * 只读; 写入由 scripts/services/market/internal/index_constituents.py import --commit 整表重建
 *
 * @author sichu huang
 * @since 2026/10/16
 **/
@Mapper
public interface IndexConstituentCoverageMapper extends BaseMapper<IndexConstituentCoverage> {
}
